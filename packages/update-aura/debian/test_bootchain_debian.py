"""The shared Stage 2 updater on Debian's layout.

test_bootchain.py is the shared suite for bootchain.py and runs unchanged.
These cases cover what bootchain_debian.py changes (no /boot/dtb, the apt
refusal) on Debian's kernel layout (/boot/vmlinuz-<release>,
/usr/lib/modules/<release>/dtb/apple), and repeat the trial transactions on
that layout: arm, commit on the trial boot, keep the live image after a
fallback, the guard's reboot, the DT ABI guard and an aura update on the same
kernel after a commit. They follow alarm-aurora's Arch layout suite.
"""
import gzip
import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

PACKAGE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    'bootchain_debian', Path(os.environ.get('BOOTCHAIN_DEBIAN_MODULE', PACKAGE / 'bootchain_debian.py')))
debian = importlib.util.module_from_spec(spec)
spec.loader.exec_module(debian)
bootchain = debian.bootchain


@unittest.skipUnless(shutil.which('dtc') and shutil.which('fdtget'), 'requires dtc')
class DebianLayout(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.env = {'TARGET': '/esp/m1n1/boot.bin', 'M1N1': '/usr/lib/asahi-boot/m1n1.bin',
                    'U_BOOT': '/usr/lib/asahi-boot/u-boot-nodtb.bin'}
        self.put('/usr/lib/asahi-boot/m1n1.bin', b'AURA')
        self.put('/usr/lib/asahi-boot/u-boot-nodtb.bin', b'U-BOOT')
        self.target = self.put('/esp/m1n1/boot.bin', b'GOOD-STAGE2')
        self.backup = self.put('/esp/m1n1/boot.bin.old', b'OLDER-STAGE2')
        (self.root / 'boot').mkdir()

    def put(self, path, content):
        path = self.root / path.lstrip('/')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def dtb(self, board, cells):
        dts = f'''/dts-v1/; / {{ compatible = "apple,{board}", "apple,t8112";
                  dart {{ compatible = "apple,t8110-dart"; #iommu-cells = <{cells}>; }}; }};'''
        return subprocess.check_output(['dtc', '-q', '-I', 'dts', '-O', 'dtb'], input=dts.encode())

    def kernel(self, release, cells=1, board='j413', generation=1, initrd=True):
        """A kernel package as linux-aurora's linux-image-<release> installs it, and dracut's initrd."""
        self.put(f'/boot/vmlinuz-{release}', release.encode())
        if initrd:
            self.put(f'/boot/initrd.img-{release}', b'initrd')
        if generation is not None:
            self.put(f'/usr/lib/modules/{release}/dtb-abi', f'{generation}\n'.encode())
        return self.put(f'/usr/lib/modules/{release}/dtb/apple/t8112-{board}.dtb', self.dtb(board, cells))

    def apply(self):
        debian.DebianUpdate(self.root, self.env).apply()

    def unchanged(self):
        self.assertEqual(self.target.read_bytes(), b'GOOD-STAGE2')
        self.assertEqual(self.backup.read_bytes(), b'OLDER-STAGE2')
        self.assertFalse((self.root / 'boot/dtb').exists())

    def install_aurora_dropin(self):
        return self.put(
            '/etc/default/grub.d/49-aurora-kernel-first.cfg',
            (PACKAGE / '49-aurora-kernel-first.cfg').read_bytes(),
        )

    def test_aurora_kernel_trees_win_over_a_higher_asahi_kernel(self):
        # After an upgrade from Asahi Debian the Asahi kernel stays for
        # recovery; GRUB boots Aurora's kernel first (49-aurora-kernel-first.cfg),
        # so the trees must come from it, also after a later Asahi kernel.
        self.install_aurora_dropin()
        self.kernel('7.3.8+deb14-asahi', 3, generation=None)
        blob = self.kernel('7.3.0-10-aurora', 5).read_bytes()
        self.kernel('7.3.9+deb14-asahi', 4, generation=None)
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + blob))
        newer = self.kernel('7.3.0-11-aurora', 6).read_bytes()
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + newer))

    def test_explicit_grub_top_level_override_wins_for_asahi_and_aurora(self):
        # With GRUB_DEFAULT=0 and an explicit GRUB_TOP_LEVEL override,
        # 49-aurora-kernel-first.cfg leaves GRUB_TOP_LEVEL untouched; Stage 2
        # must select DTBs from the same kernel GRUB puts at index 0.
        self.install_aurora_dropin()
        asahi = self.kernel('7.3.8+deb14-asahi', 3, generation=None).read_bytes()
        aurora_old = self.kernel('7.3.0-9-aurora', 4).read_bytes()
        aurora_new = self.kernel('7.3.0-10-aurora', 5).read_bytes()

        # Explicit Asahi override in /etc/default/grub with GRUB_DEFAULT=0.
        self.put('/etc/default/grub',
                 b'GRUB_DEFAULT=0\nGRUB_TOP_LEVEL=/boot/vmlinuz-7.3.8+deb14-asahi\n')
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + asahi))

        # Explicit Aurora override (even an older Aurora kernel) wins over newer Aurora.
        self.put('/etc/default/grub',
                 b'GRUB_DEFAULT=0\nGRUB_TOP_LEVEL="/boot/vmlinuz-7.3.0-9-aurora"\n')
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + aurora_old))

        # Explicit override in a drop-in before 49-aurora-kernel-first.cfg wins too,
        # including GRUB_DEFAULT=0 set in a drop-in.
        self.put('/etc/default/grub', b'GRUB_DEFAULT=saved\n')
        self.put('/etc/default/grub.d/10-local.cfg',
                 b'GRUB_DEFAULT=0\nGRUB_TOP_LEVEL=/boot/vmlinuz-7.3.8+deb14-asahi\n')
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + asahi))

        # A later drop-in clearing GRUB_TOP_LEVEL after 49-aurora-kernel-first.cfg
        # restores plain reverse-version order (Asahi > Aurora).
        (self.root / 'etc/default/grub.d/10-local.cfg').unlink()
        self.put('/etc/default/grub', b'GRUB_DEFAULT=0\n')
        self.put('/etc/default/grub.d/99-plain-order.cfg', b'GRUB_TOP_LEVEL=""\n')
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + asahi))

        # Removing the override restores 49-aurora-kernel-first.cfg (newest Aurora).
        (self.root / 'etc/default/grub.d/99-plain-order.cfg').unlink()
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + aurora_new))

    def test_absent_commented_and_edited_aurora_dropin(self):
        # Deleting, commenting out, or editing 49-aurora-kernel-first.cfg is a
        # supported admin choice (dpkg conffile): absence or comments must fall
        # back to plain version order, literal edits must be honored, and
        # unsupported dynamic shell edits must be refused. Include /etc/machine-id
        # as on real Debian systems so version ordering is verified without BLS
        # machine-id dash splitting.
        self.put('/etc/machine-id', b'0123456789abcdef0123456789abcdef\n')
        asahi = self.kernel('7.3.8+deb14-asahi', 3, generation=None).read_bytes()
        aurora = self.kernel('7.3.0-10-aurora', 5).read_bytes()
        self.put('/etc/default/grub', b'GRUB_DEFAULT=0\n')

        # 1. Absent drop-in: plain reverse-version order selects Asahi over Aurora.
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + asahi))

        # 2. Commented-out drop-in: also inactive, selects Asahi.
        shipped = (PACKAGE / '49-aurora-kernel-first.cfg').read_text()
        commented = '\n'.join(f'# {line}' for line in shipped.splitlines()) + '\n'
        self.put('/etc/default/grub.d/49-aurora-kernel-first.cfg', commented.encode())
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + asahi))

        # 3. Drop-in replaced with a literal Asahi override: honored even when
        #    a higher-versioned Aurora kernel is installed.
        aurora_higher = self.kernel('7.4.0-1-aurora', 6).read_bytes()
        self.put('/etc/default/grub.d/49-aurora-kernel-first.cfg',
                 b'GRUB_TOP_LEVEL=/boot/vmlinuz-7.3.8+deb14-asahi\n')
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + asahi))

        # Restoring the shipped drop-in promotes the newest Aurora kernel again.
        self.install_aurora_dropin()
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + aurora_higher))
        self.assertNotEqual(aurora, aurora_higher)

        # 4. Drop-in edited to unsupported dynamic or conditional shell syntax: refuses.
        self.target.write_bytes(b'GOOD-STAGE2')
        self.backup.write_bytes(b'OLDER-STAGE2')
        for script in (
            b'if true; then\n  GRUB_TOP_LEVEL=$(ls /boot/vmlinuz-* | tail -n1)\nfi\n',
            b'if [ -n "$CUSTOM" ]; then\n  GRUB_TOP_LEVEL=/boot/vmlinuz-7.3.8+deb14-asahi\nfi\n',
        ):
            self.put('/etc/default/grub.d/49-aurora-kernel-first.cfg', script)
            with self.assertRaisesRegex(bootchain.Refused, 'dynamic GRUB_TOP_LEVEL'):
                self.apply()
            self.unchanged()

    def test_dynamic_grub_top_level_refuses(self):
        self.kernel('7.3.8+deb14-asahi', 3, generation=None)
        self.kernel('7.3.0-10-aurora', 5)
        self.put('/etc/default/grub',
                 b'GRUB_DEFAULT=0\nGRUB_TOP_LEVEL=$(ls /boot/vmlinuz-* | head -n1)\n')
        with self.assertRaisesRegex(bootchain.Refused, 'dynamic GRUB_TOP_LEVEL'):
            self.apply()
        self.unchanged()

    def test_shared_kernel_name_is_promoted_beside_asahi_and_older_aurora_kernels(self):
        self.install_aurora_dropin()
        self.kernel('7.3.8+deb14-asahi', 3, generation=None)
        self.kernel('7.3.0-10-aurora', 5)
        self.kernel('7.3.0-aurora2', 6)
        blob = self.kernel('7.3.0-aurora10', 7).read_bytes()
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + blob))

    def test_a_release_wins_over_its_release_candidates(self):
        self.install_aurora_dropin()
        self.kernel('7.3.0-aurora10', 4)
        self.kernel('7.4.0-rc2-aurora1', 5)
        candidate = self.kernel('7.4.0-rc10-aurora1', 6).read_bytes()
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + candidate))
        release = self.kernel('7.4.0-aurora1', 7).read_bytes()
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + release))

    def test_a_kernel_without_its_initrd_is_not_promoted(self):
        # dpkg configures update-aura before a new kernel's dracut run, which
        # can also fail; that kernel could not reach the root disk.
        self.install_aurora_dropin()
        self.kernel('7.3.8+deb14-asahi', 3, generation=None)
        blob = self.kernel('7.3.0-10-aurora', 5).read_bytes()
        newer = self.kernel('7.4.0-aurora2', 6, initrd=False).read_bytes()
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + blob))
        self.put('/boot/initrd.img-7.4.0-aurora2', b'initrd')
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + newer))

    def test_dropin_picks_the_kernel_stage2_picks(self):
        names = ['7.3.8+deb14-asahi', '7.3.0-10-aurora', '7.3.0-aurora2', '7.3.0-aurora10', '7.3.0-aurora11.old']
        candidates = ['7.4.0-rc2-aurora1', '7.4.0-rc10-aurora1']
        for present, without_initrd, wanted in (
                (names, (), '7.3.0-aurora10'), (names[:2], (), '7.3.0-10-aurora'), (names[:1], (), None),
                (names + candidates, (), '7.4.0-rc10-aurora1'),
                (names + candidates + ['7.4.0-aurora1'], (), '7.4.0-aurora1'),
                (names, ('7.3.0-aurora10',), '7.3.0-aurora2'),
                (names[:2], ('7.3.0-10-aurora',), None)):
            with tempfile.TemporaryDirectory() as directory:
                for name in present:
                    (Path(directory) / f'vmlinuz-{name}').touch()
                    if name not in without_initrd:
                        (Path(directory) / f'initrd.img-{name}').touch()
                script = (PACKAGE / '49-aurora-kernel-first.cfg').read_text().replace('/boot/', directory + '/')
                found = subprocess.run(['sh', '-euc', script + '\nprintf %s "${GRUB_TOP_LEVEL-}"'], check=True,
                                       capture_output=True, text=True).stdout
                self.assertEqual(found, f'{directory}/vmlinuz-{wanted}' if wanted else '')

    def test_a_kept_older_dropin_promotes_only_the_older_names(self):
        # dpkg keeps a conffile the admin chose to keep; GRUB then runs the old text.
        shipped = (PACKAGE / '49-aurora-kernel-first.cfg').read_text()
        pre_rc = shipped.replace(" | sed 's/-rc/~rc/' | LC_ALL=C sort -V | sed 's/~rc/-rc/'", ' | sort -V')
        self.assertNotEqual(pre_rc, shipped)
        without_check = ''.join(line for line in pre_rc.splitlines(True) if '|| continue' not in line)
        self.assertNotEqual(without_check, pre_rc)
        old = without_check.replace("-aurora* 2>/dev/null | grep -E -e '-aurora[0-9]*$'", '-aurora 2>/dev/null')
        self.assertNotEqual(old, without_check)
        self.put('/etc/default/grub.d/49-aurora-kernel-first.cfg', old.encode())
        self.kernel('7.3.8+deb14-asahi', 3, generation=None)
        blob = self.kernel('7.3.0-10-aurora', 5).read_bytes()
        self.kernel('7.3.0-aurora1', 6)
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + blob))

        # The drop-in of 20261023-17 promotes the newer names, with or without an initrd.
        self.put('/etc/default/grub.d/49-aurora-kernel-first.cfg', without_check.encode())
        newer = self.kernel('7.4.0-aurora1', 7, initrd=False).read_bytes()
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + newer))

        # The drop-in of 20261023-18..21 requires an initrd and sorts -rc after its release.
        self.put('/etc/default/grub.d/49-aurora-kernel-first.cfg', pre_rc.encode())
        self.put('/boot/initrd.img-7.4.0-aurora1', b'initrd')
        rc_blob = self.kernel('7.4.0-rc1-aurora1', 8).read_bytes()
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + rc_blob))

    def assert_renamed_image_durable(self, run):
        """The rename over the live image keeps the old file open, then syncs the directory and the new file."""
        events, replace, fsync = [], os.replace, os.fsync

        def held(path):
            for fd in Path('/proc/self/fd').iterdir():
                try:
                    if os.path.samestat(fd.stat(), os.stat(path)):
                        return True
                except OSError:
                    continue
            return False

        def rename(src, dst):
            event = ('rename', held(dst)) if dst == self.target else None
            replace(src, dst)
            if event:
                events.append(event)

        def sync(fd):
            fsync(fd)
            for name, path in (('file', self.target), ('directory', self.target.parent)):
                if os.path.samestat(os.fstat(fd), os.stat(path)):
                    events.append(name)

        with patch.object(os, 'replace', rename), patch.object(os, 'fsync', sync):
            run()
        start = next(i for i, event in enumerate(events) if event[0] == 'rename')
        self.assertEqual(events[start:start + 3], [('rename', True), 'directory', 'file'], events)

    def test_direct_update_makes_the_renamed_image_durable(self):
        self.kernel('7.3.0-10-aurora')
        self.assert_renamed_image_durable(self.apply)

    def test_newest_kernel_trees_are_written_with_a_backup_and_no_boot_dtb(self):
        self.kernel('7.3.0-1-aurora')
        blob = self.kernel('7.3.0-2-aurora', 5).read_bytes()
        self.apply()
        payload = self.target.read_bytes()
        self.assertTrue(payload.startswith(b'AURA' + blob))
        self.assertEqual(self.backup.read_bytes(), b'GOOD-STAGE2')
        # GRUB boots with U-Boot's tree, so Debian keeps no /boot/dtb link.
        self.assertFalse((self.root / 'boot/dtb').exists())
        self.assertFalse(list((self.root / 'boot').glob('dtb-*')))
        self.apply()
        self.assertEqual(self.backup.read_bytes(), b'GOOD-STAGE2')
        self.assertEqual(self.target.read_bytes(), payload)

    def test_retained_older_generation_refuses_and_names_apt(self):
        self.kernel('7.1.0-1-aurora', generation=0)
        self.kernel('7.2.0-1-aurora', generation=1)
        self.kernel('7.3.0-1-aurora', 5, generation=2)
        with self.assertRaises(bootchain.Refused) as result:
            self.apply()
        message = str(result.exception)
        self.assertIn('DT ABI generation 2', message)
        self.assertIn('7.1.0-1-aurora (generation 0), 7.2.0-1-aurora (generation 1)', message)
        self.assertIn("`sudo apt remove $(dpkg-query -S '/boot/vmlinuz-7.1.0-1-aurora' "
                      "'/boot/vmlinuz-7.2.0-1-aurora' | cut -d: -f1)`", message)
        self.assertNotIn('pacman', message)
        self.assertIn('Stage 2 is kept', message)
        self.assertNotIn('dnf', message)
        self.assertNotIn('/boot/dtb', message)
        self.assertNotIn('\n', message)
        self.unchanged()

    def test_removing_the_older_kernel_lets_the_new_trees_through(self):
        self.kernel('7.1.0-1-aurora', generation=0)
        new = self.kernel('7.3.0-1-aurora', 5).read_bytes()
        with self.assertRaisesRegex(bootchain.Refused, 'generation 0'):
            self.apply()
        shutil.rmtree(self.root / 'usr/lib/modules/7.1.0-1-aurora')
        (self.root / 'boot/vmlinuz-7.1.0-1-aurora').unlink()
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA' + new))

    def test_missing_marker_is_generation_one(self):
        self.kernel('7.1.0-1-aurora', generation=None)
        self.kernel('7.3.0-1-aurora')
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA'))

    def test_missing_marker_still_refuses_a_later_generation(self):
        self.kernel('7.1.0-1-aurora', generation=None)
        self.kernel('7.3.0-1-aurora', generation=2)
        with self.assertRaisesRegex(bootchain.Refused, r'7.1.0-1-aurora \(generation 1\)'):
            self.apply()
        self.unchanged()

    def test_invalid_marker_refuses(self):
        self.kernel('7.3.0-1-aurora')
        self.put('/usr/lib/modules/7.3.0-1-aurora/dtb-abi', b'one\n')
        with self.assertRaisesRegex(bootchain.Refused, 'invalid DT ABI generation'):
            self.apply()
        self.unchanged()

    def test_kernel_without_dtbs_refuses(self):
        self.kernel('7.3.0-1-aurora')
        self.put('/boot/vmlinuz-7.4.0-1-aurora', b'no trees')
        with self.assertRaisesRegex(bootchain.Refused, '7.4.0-1-aurora has no DTB directory'):
            self.apply()
        self.unchanged()

    def test_arch_dtbs_directory_is_not_debian_layout(self):
        self.put('/boot/vmlinuz-7.3.0-1-aurora', b'kernel')
        self.put('/usr/lib/modules/7.3.0-1-aurora/dtbs/t8112-j413.dtb', self.dtb('j413', 1))
        with self.assertRaisesRegex(bootchain.Refused, 'no DTB directory'):
            self.apply()
        self.unchanged()

    def test_boot_image_without_its_package_is_not_ignored(self):
        self.kernel('7.3.0-1-aurora')
        self.put('/boot/vmlinuz-7.2.0-9-gone', b'a kernel GRUB still offers')
        with self.assertRaisesRegex(bootchain.Refused, '7.2.0-9-gone has no DTB directory'):
            self.apply()
        self.unchanged()

    def test_leftover_modules_without_an_image_are_not_a_kernel(self):
        self.kernel('7.3.0-1-aurora')
        self.put('/usr/lib/modules/7.4.0-1-aurora/dtb-abi', b'9\n')
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA'))

    def test_no_kernel_preserves_stage2(self):
        with self.assertRaisesRegex(bootchain.Refused, 'no remaining installed kernels'):
            self.apply()
        self.unchanged()

    def test_unrelated_refusals_pass_through_unchanged(self):
        self.kernel('7.3.0-1-aurora')
        self.put('/proc/device-tree/compatible', b'apple,j700\0')
        with self.assertRaisesRegex(bootchain.Refused, '^selected DTBs have no apple,j700$'):
            self.apply()
        self.unchanged()

    def test_failure_before_live_rename_keeps_live_stage2(self):
        self.kernel('7.3.0-1-aurora')
        original = bootchain.os.replace
        def replace(source, destination):
            if destination == self.target:
                raise OSError('interrupted before commit')
            return original(source, destination)
        with patch.object(bootchain.os, 'replace', side_effect=replace):
            with self.assertRaises(OSError):
                self.apply()
        self.assertEqual(self.target.read_bytes(), b'GOOD-STAGE2')
        self.assertEqual(self.backup.read_bytes(), b'GOOD-STAGE2')
        self.assertFalse(list(self.target.parent.glob('.boot.bin.*')))

    def test_stage2_symlink_is_preserved(self):
        self.kernel('7.3.0-1-aurora')
        self.target.unlink()
        self.target.symlink_to('boot.bin.old')
        with self.assertRaisesRegex(bootchain.Refused, 'target is a symlink'):
            self.apply()
        self.assertEqual(self.backup.read_bytes(), b'OLDER-STAGE2')


@unittest.skipUnless(shutil.which('dtc') and shutil.which('fdtget'), 'requires dtc')
class DebianTrial(unittest.TestCase):
    setUp = DebianLayout.setUp
    put = DebianLayout.put
    dtb = DebianLayout.dtb
    kernel = DebianLayout.kernel
    apply = DebianLayout.apply
    unchanged = DebianLayout.unchanged
    RELEASE = '7.3.0-2-aurora'

    def trial_setup(self):
        self.env.update(ESP_ROOT='/esp', ESP_DEVICE='/dev/test-esp', ESP_FSTYPE='vfat')
        self.put('/proc/device-tree/compatible', b'apple,j413\0apple,t8112\0')
        self.put('/proc/device-tree/chosen/aura,stage1-version', b'1.0.0b8\0')
        self.kernel(self.RELEASE)
        self.candidate = self.target.with_name('boot.bin.next')
        self.marker = self.root / 'esp/aura-try'
        self.prev = self.target.with_name('boot.bin.prev')
        self.attempts = self.root / 'var/lib/aurora-stage2/attempts'
        self.addCleanup(patch.stopall)
        patch.object(bootchain.Update, 'check_esp').start()
        self.flush = patch.object(bootchain.Update, 'flush_esp').start()

    def trial_boot(self):
        # aura Stage 1 marks the try spent before it loads the candidate.
        self.marker.write_bytes(b'spent\nm1n1/boot.bin.next\n')
        self.put('/proc/device-tree/chosen/aurora,trial', b'm1n1/boot.bin.next\0')

    def commit(self):
        debian.DebianUpdate(self.root, self.env).commit()

    def guard(self):
        debian.DebianUpdate(self.root, self.env).guard()

    def sane(self):
        self.put('/sys/kernel/debug/devices_deferred', b'')
        self.put('/proc/device-tree/soc/dcp/compatible', b'apple,t8112-dcp\0')
        platform = self.root / 'sys/bus/platform/devices/dcp'
        platform.mkdir(parents=True)
        (platform / 'of_node').symlink_to(self.root / 'proc/device-tree/soc/dcp')
        driver = self.root / 'sys/bus/platform/drivers/dcp'
        driver.mkdir(parents=True)
        (platform / 'driver').symlink_to(driver)
        original = bootchain.subprocess.check_output
        def output(command, **kwargs):
            if command[0] == 'findmnt':
                return '/dev/mapper/root[/root]\n'
            if command[0] == 'lsblk':
                return 'dm-0\nnvme0n1p6\nnvme0n1\n'
            return original(command, **kwargs)
        patch.object(bootchain.subprocess, 'check_output', side_effect=output).start()

    def test_arm_keeps_the_live_image(self):
        self.trial_setup()
        self.apply()
        self.assertEqual(self.marker.read_bytes(), b'armed\nm1n1/boot.bin.next\n')
        self.assertTrue(self.candidate.read_bytes().startswith(b'AURA'))
        self.assertEqual(self.target.read_bytes(), b'GOOD-STAGE2')
        self.assertEqual(self.backup.read_bytes(), b'OLDER-STAGE2')
        self.assertFalse(self.prev.exists())
        self.assertTrue((self.attempts / hashlib.sha256(self.candidate.read_bytes()).hexdigest()).exists())
        self.commit()  # Still on the ordinary boot that armed it.
        self.assertTrue(self.marker.exists())
        self.assertEqual(self.target.read_bytes(), b'GOOD-STAGE2')

    def test_trial_boot_commits(self):
        self.trial_setup()
        self.apply()
        payload = self.candidate.read_bytes()
        self.trial_boot()
        self.sane()
        self.commit()
        self.assertEqual(self.target.read_bytes(), payload)
        self.assertEqual(self.prev.read_bytes(), b'GOOD-STAGE2')
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.candidate.exists())
        self.apply()  # The kernel hook on the same boot does not rearm.
        self.assertFalse(self.marker.exists())
        with patch.object(bootchain.subprocess, 'run') as command:
            self.guard()
        command.assert_not_called()

    def test_fallback_keeps_the_live_image_and_never_rearms_this_kernel(self):
        self.trial_setup()
        self.apply()
        payload = self.candidate.read_bytes()
        # aura spent the try, the candidate failed, the configured image booted.
        self.marker.write_bytes(b'spent\nm1n1/boot.bin.next\n')
        with patch('builtins.print') as log:
            self.commit()
        self.assertIn('previous Stage 2 verified on disk', log.call_args[0][0])
        self.assertEqual(self.target.read_bytes(), b'GOOD-STAGE2')
        self.assertEqual(self.candidate.read_bytes(), payload)
        self.apply()
        self.assertTrue(self.marker.read_bytes().startswith(b'spent\n'))
        self.assertEqual(self.target.read_bytes(), b'GOOD-STAGE2')

    def test_aura_update_on_the_same_kernel_trials_after_a_commit(self):
        self.trial_setup()
        self.apply()
        self.trial_boot()
        self.sane()
        self.commit()
        committed = self.target.read_bytes()
        # Same boot, same kernel release: the new aura still gets its trial.
        self.put('/usr/lib/asahi-boot/m1n1.bin', b'AURA-2')
        self.apply()
        self.assertEqual(self.marker.read_bytes(), b'armed\nm1n1/boot.bin.next\n')
        self.assertTrue(self.candidate.read_bytes().startswith(b'AURA-2'))
        self.assertEqual(self.target.read_bytes(), committed)
        with patch.object(bootchain.subprocess, 'run') as command:
            self.guard()
        command.assert_not_called()

    def test_guard_reboots_an_uncommitted_trial(self):
        self.trial_setup()
        self.apply()
        self.trial_boot()
        with patch.object(bootchain.subprocess, 'run') as command:
            self.guard()
        command.assert_called_once_with(['systemctl', '--no-block', 'reboot'], check=True)
        self.assertEqual(self.target.read_bytes(), b'GOOD-STAGE2')

    def test_failed_boot_checks_refuse_the_commit(self):
        self.trial_setup()
        self.apply()
        self.trial_boot()
        self.sane()
        self.put('/sys/kernel/debug/devices_deferred', b'dcp\tplatform: waiting for supplier\n')
        with self.assertRaisesRegex(bootchain.Refused, 'DT device still deferred'):
            self.commit()
        self.assertEqual(self.target.read_bytes(), b'GOOD-STAGE2')
        self.assertTrue(self.marker.exists())

    def test_abi_refusal_precedes_every_esp_write(self):
        self.trial_setup()
        self.kernel('7.1.0-1-aurora', generation=0)
        with self.assertRaisesRegex(bootchain.Refused, 'apt remove'):
            self.apply()
        self.unchanged()
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.candidate.exists())
        self.assertFalse(self.attempts.exists())

    def test_kernel_installed_after_arming_cannot_bypass_the_abi_guard(self):
        self.trial_setup()
        self.apply()
        self.trial_boot()
        self.sane()
        self.kernel('7.1.0-1-aurora', generation=0)
        with self.assertRaisesRegex(bootchain.Refused, 'retained kernels now require an older'):
            self.commit()
        self.assertEqual(self.target.read_bytes(), b'GOOD-STAGE2')
        self.assertFalse(self.prev.exists())

    def test_stage1_without_aura_try_replaces_directly(self):
        self.trial_setup()
        self.put('/proc/device-tree/chosen/aura,stage1-version', b'1.0.0b3\0')
        self.apply()
        self.assertTrue(self.target.read_bytes().startswith(b'AURA'))
        self.assertEqual(self.backup.read_bytes(), b'GOOD-STAGE2')
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.candidate.exists())

    def test_ctxr_trial_and_commit_touch_only_the_ctxr_slot(self):
        self.trial_setup()
        self.put('/proc/device-tree/chosen/aura,stage1-version', b'1.0.0b23\0')
        self.put('/usr/share/aura/monitor-free', b'')
        self.put('/proc/device-tree/compatible', b'apple,j700\0apple,t8140\0')
        self.kernel(self.RELEASE, board='j700')
        ctxr = self.put('/esp/m1n1/boot-ctxr.bin', b'GOOD-CTXR')
        self.put('/proc/device-tree/chosen/aurora,measure-0',
                 f'stage1;0;next-stage;0;0;0;{hashlib.sha256(b"GOOD-CTXR").hexdigest()}\0'.encode())
        candidate = ctxr.with_name('boot-ctxr.bin.next')
        self.apply()
        self.assertEqual(self.marker.read_bytes(), b'armed\nm1n1/boot-ctxr.bin.next\n')
        self.assertNotIn(self.dtb('j413', 1), candidate.read_bytes())
        payload = candidate.read_bytes()
        self.marker.write_bytes(b'spent\nm1n1/boot-ctxr.bin.next\n')
        self.put('/proc/device-tree/chosen/aurora,trial', b'm1n1/boot-ctxr.bin.next\0')
        self.put('/proc/sys/kernel/osrelease', f'{self.RELEASE}\n'.encode())
        self.put('/proc/device-tree/chosen/aurora,boot-security/measurement@1/stage', b'stage2\0')
        self.put('/proc/device-tree/chosen/aurora,boot-security/measurement@1/component', b'dtb\0')
        self.put('/proc/device-tree/chosen/aurora,boot-security/measurement@1/sha256',
                 hashlib.sha256(self.dtb('j700', 1)).digest())
        self.sane()
        # Stale Stage 1 measurement (old GOOD-CTXR) must refuse before touching ESP.
        with self.assertRaisesRegex(bootchain.Refused, 'measurement'):
            self.commit()
        self.assertEqual(ctxr.read_bytes(), b'GOOD-CTXR')
        # Matching Stage 1 measurement commits cleanly.
        self.put('/proc/device-tree/chosen/aurora,measure-0',
                 f'stage1;0;next-stage;0;0;0;{bootchain.loaded_digest(payload)}\0'.encode())
        self.commit()
        self.assertEqual(ctxr.read_bytes(), payload)
        self.assertEqual(self.target.read_bytes(), b'GOOD-STAGE2')
        self.assertFalse(self.marker.exists())

    def test_fallback_mentions_update_aura_retry_and_retry_rearms(self):
        self.trial_setup()
        self.apply()
        payload = self.candidate.read_bytes()
        self.marker.write_bytes(b'spent\nm1n1/boot.bin.next\n')
        with patch('builtins.print') as log:
            self.commit()
        self.assertIn('sudo update-aura --retry', log.call_args[0][0])
        debian.DebianUpdate(self.root, self.env).retry_trial()
        self.assertEqual(self.marker.read_bytes(), b'armed\nm1n1/boot.bin.next\n')
        self.assertEqual(self.candidate.read_bytes(), payload)
        self.assertEqual(self.target.read_bytes(), b'GOOD-STAGE2')


    def test_uboot_is_ordered_by_source_on_both_paths(self):
        # The live 870bd781 built Dec 15 23:46 and 1a09488a (committed 13:34,
        # built 16:25): by source 1a09488a is the newer one.
        live = b'UBOOT\0U-Boot 2026.07-g870bd78147dd (Dec 15 2026 - 23:46:00 +0000)\0'
        newer = b'UBOOT\0U-Boot 2026.07-aurora-src.20261215133403-g1a09488a581d (Dec 15 2026 - 13:34:03 +0000)\0'
        older = b'UBOOT\0U-Boot 2026.07-aurora-src.20261213213319-g6b1f3670f231 (Dec 13 2026 - 21:33:19 +0000)\0'
        for stage1, packaged, armed in (('1.0.0b8', newer, True), ('1.0.0b8', older, False),
                                        ('1.0.0b3', newer, True), ('1.0.0b3', older, False)):
            with self.subTest(stage1=stage1, packaged=packaged):
                self.setUp()
                self.trial_setup()
                self.put('/proc/device-tree/chosen/aura,stage1-version', f'{stage1}\0'.encode())
                tree = bootchain.FDT_MAGIC + (40).to_bytes(4, 'big') + bytes(32)
                composed = b'AURA' + tree + gzip.compress(live, mtime=0) + b'display=120\n'
                self.target.write_bytes(composed)
                self.put('/usr/lib/asahi-boot/u-boot-nodtb.bin', packaged)
                with patch('builtins.print'):
                    self.apply()
                if stage1 == '1.0.0b8':
                    self.assertEqual(self.marker.exists(), armed)
                    self.assertEqual(self.target.read_bytes(), composed)
                else:
                    self.assertEqual(self.target.read_bytes() != composed, armed)

if __name__ == '__main__':
    unittest.main()
