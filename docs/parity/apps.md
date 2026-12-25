# Networking, storage and applications

Debian testing (forky) at snapshot `20261221T143900Z`.

| alarm-aurora | Debian source | Kind | Version | Status |
| --- | --- | --- | --- | --- |
| networkmanager-aurora | network-manager | rebuild | 1.58.1-1+b1+aurora3 | built (emulated, nocheck) |
| iwd-aurora | iwd | rebuild | 3.12-2+aurora1 | built (cross) |
| udisks2 | udisks2 | debian | 2.12.1-1 | debian (upstream f032f09cc760) |
| docker | docker.io | rebuild | 28.5.2+dfsg4-5+aurora1 | built (emulated, nocheck) |
| firefox | firefox | rebuild of unstable's 162.0-1 | 162.0-1+aurora1 | built (native arm64) |
| gtk2 | gtk+2.0 | debian | 2.24.33-10 | debian |
| aurora-system-fixes | aurora-system-fixes | native | 1.37 | built (cross) |
| aurora-keep-config | | n/a | | n/a |
| aurora-omarchy-polkit | | n/a | | n/a |
| omarchy-ane-tools | omarchy-ane-tools | upstream | 0.5.14-2 | built (emulated, with its test) |
| mil-hwx-compiler | mil-hwx-compiler | upstream | 0.3.1-1 | recipe; blocked on extra sources (built emulated from a simulated source package) |
| omdrop-awdl | omdrop-awdl | upstream | 0.10.5-1 | recipe; blocked on extra sources (built from a simulated source package) |

"emulated" is `scripts/build-package` without `--cross` (arm64 build root under
qemu-user). "nocheck" means the local build ran with `DEB_BUILD_OPTIONS=nocheck`
to save emulation time; the native CI build runs the test suites.

## Per package

### network-manager (networkmanager-aurora)

- Binaries: network-manager, network-manager-tui, network-manager-ovs,
  network-manager-team, network-manager-dev, network-manager-l10n,
  network-manager-config-connectivity-debian, libnm0, libnm-dev, gir1.2-nm-1.0.
- Patch: `0101-manager-keep-wake-on-lan-devices-that-are-still-activated-after-wake.patch`,
  unchanged from alarm-aurora (applies with a 30-line offset).
- Upstream fixes from nm-1-58, the same as alarm-aurora's, until Debian ships
  1.58.2: `0002-n-dhcp4-probe-only-raise-lease-events-once-the-lease-is-valid.patch`
  (CVE-2026-132787) and
  `0003-dhcp-fix-use-after-free-after-repeated-DHCPv6-leases-with-DAD-pending.patch`
  (CVE-2026-135229).
- Aurora's own: `0104-iwd-hand-over-the-networks-saved-before-IWD-was-used.patch`.
  Without it, changing to `network-manager-iwd` asks for every saved Wi-Fi
  password again (#414). `tests/nm-iwd-saved-networks-vm.sh` tests it in a VM.
- Not carried: alarm-aurora's `0001-libnm-glib-aux-rename-_s1-variable-to-avoid-shadowing.patch`
  (Arch's GLib 2.89 test fix); Debian 1.58.1-1 already has the same fix as
  `Fix-test-suite-failure-with-glib-2.89.patch`.
- Not carried: everything else alarm-aurora's PKGBUILD does is Arch packaging
  (meson options, `ping.archlinux.org` connectivity check, the empty
  NetworkManager.conf, the split of libnm and nm-cloud-setup, the
  `aurora-keep-config` dependency). Debian's packaging stays as it is.
- `"cross": false`: Debian's Build-Depends need python3-gi and
  gobject-introspection for the host architecture beside the build
  architecture's meson, which apt cannot resolve in a cross build root. Built
  emulated in 15 minutes with nocheck.
- Version: `1.58.1-1+b1+aurora3` sorts above Debian testing's arm64 binNMU `1.58.1-1+b1`.

### iwd (iwd-aurora)

- Binaries: iwd, network-manager-iwd.
- Patches (all apply unchanged): the OWE offload pair
  `0101-linux-update-nl80211.h-for-the-OWE-offload-ext-features.patch` and
  `0102-netdev-support-OWE-on-FullMAC-devices-that-offload-it.patch` (Aurora,
  for the MacBook Neo's MT7932), and Arch's four oss-security 2026/08/02 fixes
  `0001`-`0004` (rrm beacon report overflow, HE capabilities width set,
  `mde_equal`, FTE sub-element underflow). Debian 3.12-1 carries none of the
  four (its series is only its three packaging patches), so they stay.
- Not carried: `0001-use-network-group-for-unprivileged-access.diff`, Arch's
  `network` group. Debian keeps upstream's `netdev` group.
- Not carried: Arch's configure options (`--enable-wired`, `--enable-ofono`,
  `--enable-hwsim`, `--disable-tools`) and its removal of `unit/test-storage`;
  Debian's build stays as it is.

### udisks2

- Dropped: Debian testing snapshot `20261221T143900Z` carries `udisks2 2.12.1-1`
  and `libblockdev3 3.6.0-2`, which already include upstream commit
  `f032f09cc760` (sizing NVMe drives from their namespaces). The earlier
  `2.11.2-1+aurora2` rebuild is no longer needed.

### docker.io (docker)

- Binaries: docker.io, docker-cli, docker-doc, golang-github-docker-docker-dev.
- Version deviation: alarm-aurora builds Docker 29.9.2 from upstream; Debian
  testing has 28.5.2+dfsg4-5. Aurora's patch applies to 28.5.2 after a rebase:
  `0001-libnetwork-query-permanent-policies-before-creating-docker-forwarding.patch`
  moves the path from `daemon/libnetwork/iptables/` (moby v2) to
  `engine/libnetwork/iptables/` and keeps 28.5.2's `map[string]interface{}`
  context. The code is unchanged; in 28.5.2 `errors` is github.com/pkg/errors,
  whose `As` the patch's call resolves to. The added unit test
  (`TestSetupDockerForwardingPolicy`, no root, no firewalld) is part of the
  patch; it was not run locally (nocheck) and runs in Debian's
  `hack/test/unit` on the CI build.
- Not carried: alarm-aurora's `docker.sysusers` (Debian's packaging creates the
  docker group itself) and its Arch build of cli, daemon and tini.
- `"cross": false`: Debian's golang-*-dev Build-Depends are Architecture: all
  without Multi-Arch: foreign, so a cross build root cannot install them.
  Built emulated in 18 minutes with nocheck.

### firefox (rebuild of unstable's firefox)

- Decision: ship the current Firefox, as every other Aurora distribution
  does (alarm-aurora and omarchy-aurora 160.0, fedora-aurora 160.0.1,
  nixos-aurora nixpkgs' `firefox-unwrapped`), not Debian testing's ESR.
  Debian testing ships only firefox-esr; the rapid-release `firefox` lives in
  unstable and never migrates. The recipe rebuilds unstable's 162.0-1
  (`"suite": "unstable"` and `"snapshot": "20261209T120000Z"` in its `debian`
  object); the build root stays testing at `images/base.json`'s snapshot.
  Firefox 162 requires NSS 3.134 while the pinned `20261120T000000Z` testing
  snapshot carries `libnss3-dev` 2:3.132-1, so `packaging.patch` uses Firefox's
  bundled NSS (as Debian itself does on `bullseye`/`bookworm`/`trixie`). Every
  other versioned build dependency resolves in the pinned testing snapshot
  (libnspr4-dev 2:4.40-1, rustc/cargo 1.98.1, cbindgen 0.29.4, nodejs 24,
  clang/lld and the wasm32 libraries 21.1.8), so the binaries depend only on
  testing's libraries. Binaries keep Debian's names:
  firefox and the firefox-l10n-* packages. The images install `firefox`.
- Patch: `rdd-v4l2-request.patch`, the file alarm-aurora, fedora-aurora and
  nixos-aurora carry, split at its two commits into `patches/0001-…` and
  `patches/0002-…` and otherwise unchanged (concatenated they are the same
  file, sha256 8bf37b91…): dpkg-source refuses a quilt patch that changes
  the same file twice. The two commits allow
  V4L2 stateless decoders in the RDD sandbox (Mozilla bug 2080696, still
  unfixed in Firefox 162.0) and sysinfo there for Mesa's zink driver. Firefox
  162 builds with `MOZ_ENABLE_V4L2` on arm64 and `MOZ_ENABLE_VAAPI`, so the
  patched code is compiled. Mozilla bug 2084900 (`wayland-shm-texture2d`)
  landed upstream in 162.0 and is not needed.
- Not carried: `0001-Install-under-remoting-name.patch`, which is Arch's (Jan
  Steffens) for installing several channels side by side, imported with
  ALARM's recipe, not an Aurora change. Not carried either: ALARM's
  mozconfig, `vendor.js`, `distribution.ini`, desktop file, metainfo and
  icons; Debian's packaging provides its own.
- Build: without debug symbols on arm64 (`packaging.patch` adds arm64 to
  Debian's `--disable-debug-symbols` case, which riscv64 already uses), as
  alarm-aurora (`RUSTFLAGS=-Cdebuginfo=0`, `-g0`) and fedora-aurora
  (`-Cdebuginfo=0` on aarch64, `-g1`, no debuginfo package) build Firefox for
  aarch64. With Debian's debug info (`-C debuginfo=2`), rustc needed more than
  13 GB of memory for gkrust alone and was killed on a 15 GB machine even with
  one job. Firefox's Cargo release profile sets no `debug`, so the switch
  gives Rust debuginfo 0; Debian's rules already strip `-g` from the C/C++
  flags. Rust LTO stays as Debian sets it (no PGO). Built natively on arm64
  (`"cross": false`).
- Built on 2026-12-10 on an M1 Mac mini (16 GB, Debian, 16K pages) with
  `TMPDIR=/var/tmp AURORA_BUILD_JOBS=2` pinned to the four P-cores
  (`taskset -c 4-7`) inside the pinned `20261120T000000Z` testing arm64
  build root: 1 h 29 min 50 s (`Build-Time: 5181 s`), 18.8 GB peak disk
  (`18,811,356 KiB` sbuild figure), memory never short once debug info was
  off. 105 packages: `firefox` (74 MB), `firefox-dbgsym` (8.8 MB, symbol
  tables only) and 103 `firefox-l10n-*`. `firefox` bundles NSS 3.134
  (`/usr/lib/firefox/libnss3.so`, `libsoftokn3.so`, `libfreeblpriv3.so` via
  `dependentlibs.list`) and carries no `libnss3` runtime dependency; every
  dependency resolves in the pinned testing snapshot. `libxul.so` contains
  the patched RDD broker path (`/sys/dev/char/%u:%u/uevent`).
- Tracking: unstable uploads a new Firefox about every four weeks, and each
  one needs a version bump here (alarm-aurora's track-firefox workflow does
  the same for ALARM's). Not automated yet.
- Hardware decoding: verified on a MacBook Air M1 (J313, Debian testing,
  Sway Wayland) upgrading from `160.0.1-1+aurora1` to `162.0-1+aurora1`:
  `firefox --version` reports `Mozilla Firefox 162.0`, RDD advertises
  `H264`/`VP9`/`HEVC` `HWDEC` (`H264`/`HEVC` `HWENC`) through
  `aurora_drv_video.so` (`libva-v4l2request`), and live playback decoded
  3840x2160 H.264 into client-exported NV12 DMA-BUFs via `/dev/video11`
  (`avd`) + `/dev/media0` inside the patched RDD sandbox with 0 sandbox
  denials.

### gtk+2.0 (gtk2): debian

- alarm-aurora builds GTK 2 only because Arch Linux ARM dropped it and Valve's
  native ARM64 Steam client loads `libgtk-x11-2.0.so.0`. Debian testing ships
  gtk+2.0 2.24.33-10 for arm64 (libgtk2.0-0t64 2.24.33-10+b2).
- `0002-Stop-looking-for-modules-in-cwd.patch` (CVE-2024-6655) is in Debian as
  `debian/patches/CVE-2024-6655.patch`, the same change.
- `0001-Lower-severity-of-XID-collision-warnings.patch` is Arch's (Jan
  Steffens): a `g_warning` becomes `g_debug`. Cosmetic Arch housekeeping, not
  an Aurora change; not carried.
- The rest is Arch packaging (the pacman hook for the input-method cache,
  which Debian's triggers do; the Adwaita gtkrc defaults; removing
  gtk-update-icon-cache). No recipe.

### aurora-system-fixes (native, 1.20)

Based on alarm-aurora's 1-15 (a native version has no revision), plus
Debian-specific platform drop-ins (`60-aurora-gpu-switcheroo.hwdb` in 1.16,
`/etc/chromium.d/90-aurora-vaapi` and `/etc/mpv/mpv.conf` in 1.17). Arch: all.
Depends: systemd, udev, bluez (>= 5.87), ethtool, iw, procps, aurora-panel-nits,
aurora-nvram, aurora-btsync (the last three are aurora-bless's binaries, as in
alarm-aurora; Debian testing has bluez 5.88). Every file:

| File | Installed as | Decision |
| --- | --- | --- |
| 50-after-swapfile.conf | /usr/lib/systemd/system/var-swap-swapfile2.swap.d/ | kept |
| 61-aurora-dmi-id.rules | /usr/lib/udev/rules.d/ | kept (`/usr/bin/sed` exists with merged /usr) |
| 60-aurora-dmi-vendor.hwdb | /usr/lib/udev/hwdb.d/ | kept (udev's trigger updates hwdb) |
| 62-aurora-gpu-render-only.rules | /usr/lib/udev/rules.d/ | kept |
| aurora-wake-for-network | /usr/lib/aurora/ | kept (ethtool and iw are in /usr/sbin, which its PATH has) |
| 63-aurora-wake-for-network.rules | /usr/lib/udev/rules.d/ | kept |
| 64-aurora-trackpad-clicks.rules | /usr/lib/udev/rules.d/ | kept |
| 60-aurora-trackpad-palms.quirks | removed in 1.20 | libinput handles palms without board overrides |
| 60_aurora-apple-keys.gschema.override | /usr/share/glib-2.0/schemas/ | kept; glib's trigger compiles it. `dh_installgsettings` is skipped so the package does not pull in a GSettings backend (alarm-aurora has none either) |
| 90-aurora-reboot-watchdog.conf | /usr/lib/systemd/system.conf.d/ | kept |
| aurora-power-defaults.service | /usr/lib/systemd/system/, plus the static `sysinit.target.wants` link | kept; `/usr/bin/sysctl` changed to `/usr/sbin/sysctl` (Debian's procps). Not started on installation and not stopped on upgrade (`dh_installsystemd --no-start --no-stop-on-upgrade`), as with pacman |
| aurora-install-keys, aurora-install-keys.service | /usr/lib/aurora/ and /usr/lib/systemd/system/, plus the static `sysinit.target.wants` link | added (1.32): makes the BrlAPI key and ssl-cert's default TLS pair on each Mac, once; the same files as alarm-aurora's |
| drkonqi-ordering.conf | /usr/lib/systemd/user/{drkonqi-coredump-cleanup.timer,drkonqi-sentry-postman.path}.d/50-aurora-ordering.conf | kept; Debian's drkonqi 6.7.4 ships both units unchanged |
| nm-dispatcher-persist.conf | /usr/lib/systemd/system/NetworkManager-dispatcher.service.d/50-aurora-persist.conf | kept; `ExecStart=/usr/lib/nm-dispatcher` changed to `/usr/libexec/nm-dispatcher` (Debian's libexecdir) |
| 60-aurora-gpu-switcheroo.hwdb | /usr/lib/udev/hwdb.d/ | added (1.16): Apple Silicon platform GPU names for switcheroo-control |
| 90-aurora-vaapi | /etc/chromium.d/ | added (1.17): enables Chromium VA-API hardware encode and GL decode (`AcceleratedVideoEncoder,AcceleratedVideoDecodeLinuxGL,ChromeOSHWVBREncoding`) via `libva-v4l2-request` without clobbering an explicit `--enable-features=` or `AURORA_CHROMIUM_VAAPI=0` |
| mpv.conf | /etc/mpv/ | added (1.17): `hwdec=auto-safe` (matching fedora-aurora; Debian's `mpv` ships no `/etc/mpv/mpv.conf`) |
| accounts-daemon-adduser.conf | /usr/lib/systemd/system/accounts-daemon.service.d/50-aurora-adduser.conf | added (1.36): Debian's accountsservice 26.27.3-2 creates users with `adduser`, but its sandbox keeps `/var/lib/adduser` (adduser 3.160 and later) and, with systemd 263, `/run/adduser` read-only |
| aurora-adduser.tmpfiles | /usr/lib/tmpfiles.d/aurora-adduser.conf | added (1.36): makes both before `accounts-daemon` starts, because systemd skips a path that is missing |
| gnome-initial-setup-copy-worker.conf | /usr/lib/systemd/user/gnome-initial-setup-copy-worker.service.d/50-aurora-gdm3-src.conf | added (1.37): Debian's GDM leaves the choices of GNOME's first setup in `/run/gdm3/gnome-initial-setup`, and the worker that copies them into the new account looks in `/run/gdm` (gdm3 51.2-1, gnome-initial-setup 51.1-2) |
| malcontent-signal.conf | (malcontent-timerd, -timer-extension-agent, -webd) | dropped: Debian testing has malcontent 0.13.1, which has none of these units (they came with malcontent 0.14). Bring back once Debian ships 0.14 without upstream af8226a7d3c3 |
| malcontent-webd-update-signal.conf | (malcontent-webd-update) | dropped, same reason |
| LICENSE | debian/copyright | MIT |

Open: alarm-aurora's `bluez>=5.87` dependency has no recorded reason (its
history is squashed); it is kept for parity.

### aurora-keep-config: n/a

On Arch, swapping a distribution package for its Aurora build (networkmanager
and networkmanager-aurora, upower and upower-aurora, gnome-settings-daemon and
gnome-settings-daemon-aurora) is a conflict removal plus a fresh install, so
pacman saves an edited backup file as `.pacsave` and installs the default; the
hook puts the edit back. The Debian rebuilds keep Debian's source and binary
names, so moving between Debian's package and Aurora's (either way) is an
ordinary upgrade or downgrade of the same package, and dpkg keeps a modified
conffile (it asks, or follows `--force-confold`/`confdef`, and keeps the new
default as `.dpkg-dist`). Nothing to port; the network-manager rebuild does
not need the dependency alarm-aurora adds. If a later Aurora package does take
over a conffile from a differently named Debian package, that case needs its
own check (dpkg-maintscript-helper), not this hook.

### aurora-omarchy-polkit: n/a

alarm-aurora's KDE and GNOME images do not install it (it is not in
`scripts/build-image`'s package lists). It is an optional companion for
Omarchy, an Arch Linux desktop setup whose Quickshell plugin manager and
pacman hooks it targets; no Debian image installs Omarchy. Debian testing has
quickshell 0.3.2 and the fprintd rebuild carries the polkit password switch, so
a port is possible later: a native package with the plugin files, the D-Bus
policy and `aurora-polkit-pam`, with dpkg maintainer scripts instead of the
three pacman hooks.

### omarchy-ane-tools (upstream, 0.5.14-2)

- Binary: omarchy-ane-tools (arm64). Installs omarchy-ane-run (libane linked
  statically), omarchy-ane-smoke, omarchy-ane-firmware-fetch, and the H13 and H14
  add fixtures in /usr/share/omarchy-ane/fixtures. Depends on
  `aurora-system-fixes (>= 1.27)` for `/dev/accel/accel*` permissions
  (`70-aurora-accel.rules` with `GROUP="accel"`, `MODE="0660"`,
  `TAG+="uaccess"` and `aurora-accel.conf` sysusers entry), matching
  alarm-aurora and fedora-aurora.
- alarm-aurora's `fix-smoke.py` is `debian/patches/smoke-fixtures-under-prefix.patch`
  (the same two replacements).
- The check is alarm-aurora's: `python3 tools/test_ane_firmware_fetch.py`
  (passed in the emulated build); `test_ane_smoke.py` is left out as there.
- `"cross": false`: libane's Makefile uses a bare `ld -r` and `gcc`.
- Note: Debian's udev gives accel nodes group render 0660 by default; the rule
  keeps alarm-aurora's accel group.

### mil-hwx-compiler (upstream, 0.3.1-1)

- Binary: mil-hwx-compiler (arm64): `/usr/bin/mil-hwxc` with the private
  libobjc2 and GNUstep Base in `/usr/lib/mil-hwx-compiler` (RUNPATH set with
  patchelf, `dh_makeshlibs -X` so no SONAME is exported), as alarm-aurora's.
- Sources: the pin plus its `extra_sources` libobjc2, gnustep-make and
  gnustep-base as Debian component tarballs (`orig-libobjc2`, `orig-gnustep-make`,
  `orig-gnustep-base`), unpacked in `libobjc2/`, `gnustep-make/`,
  `gnustep-base/`. alarm-aurora's `gnustep-base-block-ivar.patch` is
  `debian/patches/gnustep-base-block-ivar.patch` (path moved into
  `gnustep-base/`, regenerated with symmetric context, since alarm's hunk only
  applies with fuzz). `build-runtime.sh` and `install-runtime.sh` are in
  `debian/`, adapted to the component directories; the licenses go to
  debian/copyright instead of /usr/share/licenses. The build copies the
  components to `debian/runtime-src` so the source tree stays clean.
- Tests as alarm-aurora: `make test-h13` and `tests/test_h14_fixture_programs.py`,
  and install-runtime.sh checks the installed compiler's H14 add output hash.
- Build-Depends follow fedora-aurora's list (Debian names, robin-map-dev for
  libobjc2): curl and GMP are not build dependencies, so GNUstep Base is built
  without them, as on Fedora; alarm-aurora's build picks them up only because
  its build root has them.
- `"cross": false`: the build runs the compiler it builds.
- `dh_dwz` is skipped: dwz does not know clang's DWARF 5 sections
  (`.debug_str_offsets`, `.debug_addr`) and failed the first build after
  every test had passed.
- Status: built emulated (its `extra_sources` become component orig
  tarballs): the first build passed `make test-h13`, the H14 fixture
  programs and the installed compiler's H14 hash check (27 minutes), then
  stopped in dh_dwz; the rebuild with dh_dwz skipped ran with nocheck (the
  install-time hash check still runs and passed) and succeeded in 13 minutes.
  The package depends only on Debian libraries (libffi8, libicu78, libxml2-16,
  zlib1g, libstdc++6 and the like); mil-hwxc finds the private libraries
  through its RUNPATH.

### omdrop-awdl (upstream, 0.10.5-1)

- Binary: omdrop-awdl (all). Helpers in /usr/lib/omdrop (upstream's path, as
  alarm-aurora; fedora-aurora moves them to /usr/libexec), awdl0.service and
  awdl-warmup.service installed disabled and not started
  (`dh_installsystemd --no-enable --no-start`), the user unit
  airdrop-receiver.service not enabled (`dh_installsystemduser --no-enable`),
  the sleep hook, the polkit action, `99-awdl-unmanaged.conf` for
  NetworkManager, and the omdrop-plugin receiver in /usr/share/omdrop/receiver.
- Patches: alarm-aurora's three as `debian/patches/0001`-`0003`, unchanged and
  in alarm-aurora's order; its `sed` of the receiver unit is
  `0004-receiver-unit-for-the-packaged-receiver.patch` on
  `omdrop-plugin/share/airdrop-receiver.service` (the installed file is
  identical to alarm-aurora's).
- Depends map Arch's: iputils-ping, polkitd and pkexec (Debian splits pkexec),
  procps, python3-libarchive-c, plus kmod (the scripts run modprobe; Arch's
  base has it). The optdepends become Recommends: network-manager, python3-pil
  and Suggests: bluez, python3-dbus, python3-gi, keyutils.
  `Conflicts: brcmfmac-awdl-dkms` is kept although Debian has no such package.
- The check runs alarm-aurora's syntax checks and greps (Python files are
  parsed with `ast` instead of `py_compile`, so no bytecode lands in the tree).
- Note: the receiver installs omdrop-plugin's public Apple root and AAI CA
  certificates (`share/certs/apple_root_ca.pem`, `bin/apple-ca/*.pem`), as
  alarm-aurora does; they come from the upstream archive, not this repository.
- Status: built (cross); its `extra_sources` become component orig
  tarballs.

## Build notes

1. **`redistribute_source: false` is not honoured.** omarchy-ane-tools and
   mil-hwx-compiler are pinned with it because the upstream archives carry
   unrelated binary research inputs (alarm-aurora never mirrors them). A
   Debian source package ships the archive as its .orig tarball, so these
   source packages must not be published as they are. Either publish only the
   binary packages for such pins, or repack the orig without the research
   directories (Files-Excluded, a `+ds` version).
2. **Debian binNMUs sort above `+auroraN`.** Testing's arm64 network-manager
   binaries are `1.58.1-1+b1` (gtk+2.0 is `+b2`), and
   `1.58.1-1+aurora1 < 1.58.1-1+b1`. aurora-archive-keyring pins Aurora's
   archive at 995, so a fresh install takes Aurora's build; replacing an
   already installed binNMU would need 1000 or more. Alternatively the
   validator could allow a rebuild version based on the binNMU
   (`1.58.1-1+b1+aurora1`).
3. `DEB_BUILD_OPTIONS` passes through build-package to sbuild (nocheck for
   emulated builds).
4. `aurora-keep-config` and `aurora-omarchy-polkit` are n/a.

