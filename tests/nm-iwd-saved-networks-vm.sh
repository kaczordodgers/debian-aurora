#!/bin/bash
# Wi-Fi networks saved under wpa_supplicant still join after a change to iwd.
#
#   tests/nm-iwd-saved-networks-vm.sh
#
# Not part of scripts/test: run it as root in a throwaway Debian testing VM that
# has hostapd, iw, iwd, wpasupplicant and the network-manager to test installed.
# It replaces the machine's NetworkManager and iwd state, so it refuses to run
# outside a VM or next to another Wi-Fi device. The radios are mac80211_hwsim's,
# and all names and passwords are made up.
set -euo pipefail
systemd-detect-virt --quiet --vm || { echo 'Run this in a throwaway VM only.' >&2; exit 2; }
compgen -G '/sys/class/ieee80211/*' >/dev/null && { echo 'This machine already has a Wi-Fi device.' >&2; exit 2; }

state=/var/lib/iwd
saved=/etc/NetworkManager/system-connections
conf=/etc/NetworkManager/conf.d/zz-saved-networks-test.conf
work=$(mktemp -d)
cleanup() {
  systemctl stop NetworkManager iwd wpa_supplicant 2>/dev/null || true
  [[ ! -e $work/hostapd.pid ]] || kill "$(cat "$work/hostapd.pid")" 2>/dev/null || true
  ip netns del test-ap 2>/dev/null || true
  modprobe -r mac80211_hwsim || true
  rm -rf "$work" "$conf" "$saved"/test-*.nmconnection "$state"/*
}
trap cleanup EXIT

failed=0
is() { if [[ $2 == "$3" ]]; then echo "ok    $1"; else echo "FAIL  $1: '$2', expected '$3'"; failed=1; fi; }
backend() {
  printf '[device]\nwifi.backend=%s\n[keyfile]\nunmanaged-devices=*,except:type:wifi\n' "$1" >"$conf"
}
active() { nmcli -g NAME connection show --active 2>/dev/null | grep -x test-cafe || true; }
wait_active() {                 # up to 40 seconds: iwd joins after its next scan
  for _ in $(seq 80); do [[ -z $(active) ]] || break; sleep .5; done
}

systemctl stop NetworkManager iwd wpa_supplicant
rm -rf "$state"/*
modprobe mac80211_hwsim radios=2
udevadm settle
mapfile -t phys < <(ls /sys/class/ieee80211)
ip netns add test-ap
iw phy "${phys[1]}" set netns name test-ap
ap=$(ip netns exec test-ap iw dev | awk '$1 == "Interface" { print $2 }')
cat >"$work/hostapd.conf" <<EOF
interface=$ap
ssid=test cafe
hw_mode=g
channel=1
wpa=2
wpa_key_mgmt=WPA-PSK SAE
rsn_pairwise=CCMP
ieee80211w=1
wpa_passphrase=made-up-cafe-key
EOF
ip netns exec test-ap hostapd -B -P "$work/hostapd.pid" "$work/hostapd.conf" >/dev/null

# The network joins with wpa_supplicant, and NetworkManager saves it.
backend wpa_supplicant
systemctl start NetworkManager
nmcli connection add type wifi con-name test-cafe ssid 'test cafe' ipv4.method manual \
  ipv4.addresses 192.0.2.2/24 ipv6.method disabled wifi-sec.key-mgmt wpa-psk \
  wifi-sec.psk made-up-cafe-key >/dev/null
wait_active
is 'joins with wpa_supplicant' "$(active)" test-cafe
systemctl stop NetworkManager wpa_supplicant

# Networks out of reach, written while NetworkManager is stopped.
number=0
save() {                        # name, last connection or "", SSID, [connection] line, [wifi-security] lines
  local uuid; printf -v uuid '00000000-0000-4000-8000-%012d' "$((++number))"
  printf '[connection]\nid=%s\nuuid=%s\ntype=wifi\n%s\n[wifi]\nssid=%s\n[wifi-security]\n%s\n' \
    "$1" "$uuid" "$4" "$3" "$5" >"$saved/$1.nmconnection"
  chmod 600 "$saved/$1.nmconnection"
  [[ -z $2 ]] || printf '%s=%s\n' "$uuid" "$2" >>/var/lib/NetworkManager/timestamps
}
wpa=$'key-mgmt=wpa-psk\npsk='
save test-older   1700000000 'test two'     '' "${wpa}made-up-old-key"
save test-newer   1750000000 'test two'     '' "${wpa}made-up-new-key"
save test-sae     1750000001 'test.wpa3'    'autoconnect=false' $'key-mgmt=sae\npsk=made-up-sae-key'
save test-never   ''         'test never'   '' "${wpa}made-up-never-key"
save test-failed  0          'test failed'  '' "${wpa}made-up-wrong-key"
save test-private 1750000002 'test private' 'permissions=user:nobody:;' "${wpa}made-up-user-key"
save test-kept    1750000003 'test kept'    '' "${wpa}made-up-nm-key"
install -d -m700 "$state"
printf '[Security]\nPassphrase=made-up-iwd-key\n' >"$state/test kept.psk"

# The change to iwd, as network-manager-iwd and a restart make it.
backend iwd
systemctl start iwd NetworkManager
wait_active
is 'joins with iwd, by itself' "$(active)" test-cafe
nmcli connection up test-cafe >"$work/up" 2>&1 || true
is 'joins with iwd, on request' "$(active)" test-cafe
[[ -n $(active) ]] || cat "$work/up"

is 'saved networks loaded' "$(nmcli -g NAME connection show | grep -c '^test-')" 8
key() { sed -n 's/^\(Passphrase\|PreSharedKey\)=//p' "$state/$1" 2>/dev/null || true; }
count() { find "$state" -name "$1" | wc -l; }
sae="=$(printf %s test.wpa3 | od -An -tx1 | tr -d ' \n').psk"
is 'of two for one network, the last used' "$(key 'test two.psk')" made-up-new-key
is 'time of the last connection' "$(stat -c %Y "$state/test two.psk" 2>&1)" 1750000000
is 'readable for root only' "$(stat -c %a "$state/test two.psk" 2>&1)" 600
is 'WPA3' "$(key "$sae")" made-up-sae-key
is 'autoconnect off stays off' "$(grep -c '^AutoConnect=false$' "$state/$sae" 2>/dev/null)" 1
is 'saved but never used' "$(key 'test never.psk')" made-up-never-key
is 'never worked: not handed over' "$(count 'test failed*')" 0
is "one user's own: not handed over" "$(count 'test private*')" 0
is "iwd's own profile stays" "$(key 'test kept.psk')" made-up-iwd-key
exit "$failed"
