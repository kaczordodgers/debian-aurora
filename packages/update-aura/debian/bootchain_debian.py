#!/usr/bin/python3
# SPDX-License-Identifier: MIT
"""Debian layout for Aurora's shared Stage 2 updater.

bootchain.py is alarm-aurora's copy of fedora-aurora's shared updater,
unchanged. It owns the DT ABI generation guard, the aura-try trial, the
boot-time commit and the guard. Debian's kernel packages already use its
default paths, so this file only changes what differs from Fedora:

- linux-image-<release> installs /boot/vmlinuz-<release> and
  /usr/lib/modules/<release>/{dtb/apple/,dtb-abi};
- GRUB boots with the device tree U-Boot hands it, so there is no /boot/dtb
  link or /boot/dtb-<release> copy to keep (as on Arch);
- apt removes packages, so the refusal names `apt remove`;
- GRUB boots the newest Aurora kernel (*-aurora<N> or *-aurora) first even when a kernel
  of another flavour, such as an Asahi kernel kept for recovery after an
  upgrade from Asahi Debian or Ubuntu, has a higher version
  (/etc/default/grub.d/49-aurora-kernel-first.cfg sets GRUB_TOP_LEVEL), so
  the menu that picks the device trees puts it first too.
"""
import functools
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

_spec = importlib.util.spec_from_file_location(
    'bootchain', Path(os.environ.get('BOOTCHAIN_MODULE', Path(__file__).with_name('bootchain.py'))))
bootchain = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bootchain)
Refused = bootchain.Refused

# The shared refusal names Fedora's command and its /boot/dtb link.
_DNF = re.compile(r"`sudo dnf remove ((?:'[^']*'(?: |(?=`)))+)`")
_GRUB_DROPIN_NAME = '49-aurora-kernel-first.cfg'
_AURORA_LOOP_RC = (
    "for aurora_kernel in $(ls -1 /boot/vmlinuz-*-aurora* 2>/dev/null | grep -E -e '-aurora[0-9]*$'"
    " | sed 's/-rc/~rc/' | LC_ALL=C sort -V | sed 's/~rc/-rc/'); do")
# The drop-in before update-aura 20261023-22. It is a conffile, so a system may
# keep it, and it sorts -rc after its release.
_AURORA_LOOP = (
    "for aurora_kernel in $(ls -1 /boot/vmlinuz-*-aurora* 2>/dev/null | grep -E -e '-aurora[0-9]*$' | sort -V); do")
# The drop-in before update-aura 20261023-17. It is a conffile, so a system may
# keep it, and it promotes only kernels named *-aurora.
_AURORA_LOOP_OLD = 'for aurora_kernel in $(ls -1 /boot/vmlinuz-*-aurora 2>/dev/null | sort -V); do'
# Added in 20261023-18. An older drop-in promotes a kernel without its initrd too.
_AURORA_INITRD = '[ -e "/boot/initrd.img-${aurora_kernel#/boot/vmlinuz-}" ] || continue'
# Each shipped drop-in: (loop, check in it) -> (kernel names it promotes, needs the initrd, rc before release).
_AURORA_DROPINS = {
    (_AURORA_LOOP_RC, _AURORA_INITRD): (re.compile(r'-aurora[0-9]*$'), True, True),
    (_AURORA_LOOP, _AURORA_INITRD): (re.compile(r'-aurora[0-9]*$'), True, False),
    (_AURORA_LOOP,): (re.compile(r'-aurora[0-9]*$'), False, False),
    (_AURORA_LOOP_OLD,): (re.compile(r'-aurora$'), False, False),
}
_AURORA_DROPIN_START = ('if [ -z "${GRUB_TOP_LEVEL-}" ]; then',)
_AURORA_DROPIN_END = (
    'GRUB_TOP_LEVEL=$aurora_kernel',
    'done',
    'unset aurora_kernel',
    'fi',
)
_SHELL_ASSIGN = re.compile(
    r"""^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(?:'([^']*)'|"([^"]*)"|([^\s#"'`]*))(?:\s*(?:#.*)?)?$"""
)
_SHELL_UNSET = re.compile(r'^\s*unset\s+(.+?)(?:\s*(?:#.*)?)?$')
_DYNAMIC_TOP_LEVEL = re.compile(r'(?:^|[\s;|&])GRUB_TOP_LEVEL=')
_CONTROL_FLOW = re.compile(r'^(?:if|elif|else|for|while|until|case)\b')


def _newest_aurora(names, rc_before_release=True):
    """The kernel the drop-in promotes: the last one in its `sort -V`.

    With the current drop-in, `~` sorts before everything, so 7.5.0-rc1-aurora1
    is older than 7.5.0-aurora1.
    """
    keys = {name.replace('-rc', '~rc', 1) if rc_before_release else name: name for name in names}
    return keys[subprocess.run(['sort', '-V'], input='\n'.join(keys), check=True, text=True,
                               stdout=subprocess.PIPE, env={**os.environ, 'LC_ALL': 'C'}
                               ).stdout.splitlines()[-1]]


def _shipped_aurora_dropin(path):
    """What a shipped 49-aurora-kernel-first.cfg promotes, as in _AURORA_DROPINS, or None for any other file."""
    if not path.is_file():
        return None
    active = tuple(
        stripped
        for raw in path.read_text(errors='replace').splitlines()
        if (stripped := raw.strip()) and not stripped.startswith('#')
    )
    for lines, promoted in _AURORA_DROPINS.items():
        if active == _AURORA_DROPIN_START + lines + _AURORA_DROPIN_END:
            return promoted
    return None


def _apply_grub_config_file(path, state):
    """Apply literal GRUB_DEFAULT and GRUB_TOP_LEVEL assignments from a config file."""
    if not path.is_file():
        return
    active_lines = [
        (raw, stripped)
        for raw in path.read_text(errors='replace').splitlines()
        if (stripped := raw.strip()) and not stripped.startswith('#')
    ]
    has_control_flow = any(_CONTROL_FLOW.match(stripped) for _, stripped in active_lines)
    if has_control_flow and any(
        _DYNAMIC_TOP_LEVEL.search(stripped)
        or (_SHELL_UNSET.match(raw) and 'GRUB_TOP_LEVEL' in stripped.split())
        for raw, stripped in active_lines
    ):
        raise Refused(
            f'dynamic GRUB_TOP_LEVEL in {path.name} cannot be evaluated; '
            'set a literal kernel path or remove it'
        )
    for raw, stripped in active_lines:
        unset_match = _SHELL_UNSET.match(raw)
        if unset_match:
            for name in unset_match[1].split():
                if name in ('GRUB_DEFAULT', 'GRUB_TOP_LEVEL'):
                    state[name] = ''
            continue
        assign = _SHELL_ASSIGN.match(raw)
        if assign:
            name = assign[1]
            if name not in ('GRUB_DEFAULT', 'GRUB_TOP_LEVEL'):
                continue
            single_q, double_q, bare = assign[2], assign[3], assign[4]
            if single_q is not None:
                value = single_q
            elif double_q is not None:
                if '$' in double_q or '`' in double_q:
                    if name == 'GRUB_TOP_LEVEL':
                        raise Refused(
                            f'dynamic GRUB_TOP_LEVEL in {path.name} cannot be evaluated; '
                            'set a literal kernel path or remove it'
                        )
                    continue
                value = double_q
            else:
                if '$' in bare or '`' in bare:
                    if name == 'GRUB_TOP_LEVEL':
                        raise Refused(
                            f'dynamic GRUB_TOP_LEVEL in {path.name} cannot be evaluated; '
                            'set a literal kernel path or remove it'
                        )
                    continue
                value = bare
            state[name] = value
        elif _DYNAMIC_TOP_LEVEL.search(stripped):
            raise Refused(
                f'dynamic GRUB_TOP_LEVEL in {path.name} cannot be evaluated; '
                'set a literal kernel path or remove it'
            )


class DebianUpdate(bootchain.Update):
    def __init__(self, root=Path('/'), env=None, allow_downgrade=False):
        super().__init__(root, env, allow_downgrade)
        if self.env.get('AURORA_STAGE2_ALLOW_DOWNGRADE') == '1':
            self.allow_downgrade = True

    def _grub_config(self):
        """Evaluate /etc/default/grub and /etc/default/grub.d/*.cfg in grub-mkconfig order.

        Returns (grub_default, top_level) where top_level is:
        - a tuple from _AURORA_DROPINS when 49-aurora-kernel-first.cfg applies;
        - '' when no top-level promotion applies (plain reverse-version order);
        - a literal kernel path string when GRUB_TOP_LEVEL was explicitly set.
        """
        state = {}
        _apply_grub_config_file(self.path('/etc/default/grub'), state)
        dropin_dir = self.path('/etc/default/grub.d')
        dropins = sorted(dropin_dir.glob('*.cfg')) if dropin_dir.is_dir() else []
        aurora_promoted = None
        for path in dropins:
            if path.name == _GRUB_DROPIN_NAME:
                if promoted := _shipped_aurora_dropin(path):
                    if not state.get('GRUB_TOP_LEVEL'):
                        aurora_promoted = promoted
                else:
                    _apply_grub_config_file(path, state)
            else:
                after_state = {}
                _apply_grub_config_file(path, after_state)
                if 'GRUB_DEFAULT' in after_state:
                    state['GRUB_DEFAULT'] = after_state['GRUB_DEFAULT']
                if 'GRUB_TOP_LEVEL' in after_state:
                    state['GRUB_TOP_LEVEL'] = after_state['GRUB_TOP_LEVEL']
                    aurora_promoted = None

        top_level = aurora_promoted or state.get('GRUB_TOP_LEVEL', '')
        return state.get('GRUB_DEFAULT'), top_level

    def grub_default(self):
        for directory in ('/boot/grub2', '/boot/grub'):
            custom = self.path(directory + '/custom.cfg')
            if custom.is_file():
                value = self.custom_default(custom.read_text(errors='replace'))
                if value is not None:
                    return value, str(custom.relative_to(self.root))
        configured, _ = self._grub_config()
        if configured is None:
            configured = 'saved'
        if configured != 'saved':
            return (configured, 'GRUB_DEFAULT') if configured else None
        for name in ('/boot/grub2/grubenv', '/boot/grub/grubenv', '/boot/efi/EFI/fedora/grubenv'):
            entry = self.shell_assignments(self.path(name)).get('saved_entry')
            if entry:
                return entry, 'saved_entry'
        return None

    def boot_menu(self, images):
        # Debian's /etc/grub.d/10_linux sorts /boot/vmlinuz-* directly by
        # version_sort -r (grub_vercmp), without BLS <machine-id> prefixes or
        # RPM last-two-dashes splitting.
        versions = list(images)
        if self.action == 'add' and self.version not in images:
            versions.append(self.version)
        order = sorted(versions, key=functools.cmp_to_key(bootchain.grub_vercmp), reverse=True)
        menu = [(version, version, '') for version in order]
        _, top_level = self._grub_config()
        if isinstance(top_level, tuple):
            names, needs_initrd, rc_before_release = top_level
            aurora = {entry[1]: entry for entry in menu if names.search(entry[1])
                      and (not needs_initrd or self.path(f'/boot/initrd.img-{entry[1]}').exists())}
            if aurora:
                # The drop-in's own order: grub_vercmp puts 7.3.0-10-aurora after 7.3.0-aurora1.
                newest = aurora[_newest_aurora(aurora, rc_before_release)]
                menu.remove(newest)
                menu.insert(0, newest)
        elif top_level:
            norm = os.path.normpath(top_level)
            matched = [
                entry for entry in menu
                if norm in (f'/boot/vmlinuz-{entry[1]}', f'/vmlinuz-{entry[1]}')
            ]
            if matched and menu[0] is not matched[0]:
                menu.remove(matched[0])
                menu.insert(0, matched[0])
        return menu

    def plan(self):
        try:
            return super().plan()
        except Refused as error:
            message = str(error)
            if 'sudo dnf remove ' not in message:
                raise
            match = _DNF.search(message)
            if not match:
                raise
            paths = match[1].strip()
            message = (message[:match.start()] + f'`sudo apt remove $(dpkg-query -S {paths} | cut -d: -f1)`' +
                       message[match.end():]).replace('Stage 2 and /boot/dtb are kept', 'Stage 2 is kept')
            raise Refused(message) from None

    def apply(self):
        selected, _source, _own, payload = self.plan()
        payload = self.sign(payload)
        target = self.target()
        if target.is_symlink():
            raise Refused('Stage 2 target is a symlink')
        previous = target.read_bytes() if target.exists() else None
        if previous is not None and self.supports_trial():
            if previous != payload:
                self.stage_trial(selected, payload)
            else:
                unloaded = self.stage1_hold(target)
                self.withdraw_stale_trial(selected, reason=unloaded)
                if unloaded:
                    self.keep(selected, target, unloaded)
        elif previous != payload and (hold := self.stage2_hold(target, payload)):
            self.keep(selected, target, hold)
        elif previous != payload:
            # Finish and sync the candidate before changing even the backup.
            fd, name = tempfile.mkstemp(prefix=f'.{target.name}.', dir=target.parent)
            staged = Path(name)
            try:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(payload)
                    stream.flush()
                    os.fchmod(stream.fileno(), 0o644)
                    os.fsync(stream.fileno())
                if staged.read_bytes() != payload:
                    raise Refused('Stage 2 read-back failed')
                if previous is not None:
                    bootchain.replace_file(target.with_name(target.name + '.old'), previous)
                with bootchain.keep_open(target):
                    os.replace(staged, target)
                    bootchain.sync_renamed(target)
            finally:
                staged.unlink(missing_ok=True)
        elif (unloaded := self.stage1_hold(target)):
            self.keep(selected, target, unloaded)
        print(f'Stage 2 {"left unchanged" if self.held else "verified"} at {target}; DTBs from kernel {selected}')


def main():
    parser = bootchain.argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--commit', action='store_true')
    parser.add_argument('--guard', action='store_true')
    parser.add_argument('--retry', action='store_true')
    parser.add_argument('--wait-probe', action='store_true')
    parser.add_argument('--allow-downgrade', action='store_true')
    args = parser.parse_args()
    try:
        update = DebianUpdate(allow_downgrade=args.allow_downgrade)
        if args.guard:
            update.guard()
        elif args.wait_probe:
            update.wait_probe()
        elif args.commit:
            update.commit()
        elif args.retry:
            update.retry_trial()
        elif args.check:
            update.plan()
        else:
            update.apply()
    except (Refused, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'update-aura: {error}; keeping the last complete Stage 2 and trial evidence', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
