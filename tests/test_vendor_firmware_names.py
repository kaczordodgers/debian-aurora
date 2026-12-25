# SPDX-License-Identifier: MIT
import fcntl
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'packages/update-aura/debian'
FIRMWARE = ROOT / 'packages/aurora-firmware'


class VendorFirmwareNamesTests(unittest.TestCase):
    def test_dracut_modules_and_hooks_use_aurora_names(self):
        self.assertIn('depends() { echo aurora-firmware; }',
                      (FIRMWARE / 'module-setup.sh').read_text())
        self.assertIn('add_dracutmodules+=" aurora-firmware kernel-modules-aurora "',
                      (SCRIPTS / '10-aurora-vendor-firmware.conf').read_text())
        for name in ('load-aurora-firmware.sh', 'install-aurora-firmware.sh'):
            text = (SCRIPTS / name).read_text()
            self.assertNotIn(':: Asahi', text, name)
        loader = (SCRIPTS / 'load-aurora-firmware.sh').read_text()
        self.assertIn('aurora,efi-system-partition', loader)
        self.assertIn('asahi,efi-system-partition', loader)
        self.assertIn('. /usr/share/aurora-vendor-firmware/functions.sh', loader)

    def test_functions_esp_uuid_prefers_aurora_and_skips_degenerate(self):
        functions = SCRIPTS / 'functions.sh'
        good = '5a1e0001-0000-4000-8000-00000000e5b0'
        other = '6b2f0002-0000-4000-8000-00000000e5b1'
        for name, aurora_val, asahi_val in (
            ('aurora only', good.encode() + b'\0', None),
            ('asahi only', None, good.encode() + b'\0'),
            ('both valid aurora wins', good.encode() + b'\0', other.encode() + b'\0'),
            ('empty aurora', b'', good.encode() + b'\0'),
            ('nul aurora', b'\0', good.encode() + b'\0'),
            ('leading nul aurora', b'\0' + other.encode(), good.encode() + b'\0'),
            ('whitespace aurora', b' \t\n\0', good.encode() + b'\0'),
            ('malformed aurora', b'not-a-uuid\0', good.encode() + b'\0'),
        ):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                chosen = root / 'proc/device-tree/chosen'
                chosen.mkdir(parents=True)
                if aurora_val is not None:
                    (chosen / 'aurora,efi-system-partition').write_bytes(aurora_val)
                if asahi_val is not None:
                    (chosen / 'asahi,efi-system-partition').write_bytes(asahi_val)
                res = subprocess.run(
                    ['sh', '-c', f'. "{functions}" && aurora_chosen_esp_uuid'],
                    env=dict(os.environ, AURORA_INITRD_ROOT=str(root)),
                    capture_output=True, text=True,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(res.stdout.strip(), good)

    def test_uboot_carries_the_source_key_update_aura_orders_by(self):
        # update-aura's uboot_source() reads -aurora-src.<UTC commit time>-g<commit> from the banner.
        rules = (ROOT / 'packages/uboot-aurora/debian/rules').read_text()
        self.assertIn('ORIG := ../$(DEB_SOURCE)_$(DEB_VERSION_UPSTREAM).orig.tar.gz\n', rules)
        self.assertIn('archive.pax_headers["comment"]', rules)
        self.assertIn('UMAKE = SOURCE_DATE_EPOCH=$(SOURCE_EPOCH) $(MAKE) O=build-aurora', rules)
        configure = rules.split('override_dh_auto_configure:\n', 1)[1].split('\n\n', 1)[0]
        self.assertIn("grep -Eqx '[0-9a-f]{40}'", configure)
        self.assertLess(configure.index('> .scmversion'), configure.index('apple_m1_defconfig'))

    def test_update_aura_packaging_and_trigger(self):
        recipe = json.loads((ROOT / 'packages/update-aura/recipe.json').read_text())
        self.assertEqual(recipe['source'], 'update-aura')
        self.assertEqual(recipe['version'], '20261023-22')
        self.assertFalse((ROOT / 'packages/asahi-scripts').exists())

        control = (SCRIPTS / 'control').read_text()
        self.assertIn('Source: update-aura\n', control)
        self.assertIn('Package: update-aura\n', control)
        self.assertIn('asahi-scripts (= ${binary:Version})', control)
        self.assertIn('Breaks: asahi-scripts (<< 20261023-5~)\n', control)
        self.assertIn('Replaces: asahi-scripts (<< 20261023-5~)\n', control)
        self.assertIn('Package: asahi-scripts\nSection: oldlibs\n', control)
        self.assertIn('Pre-Depends: ${misc:Pre-Depends}\n', control)
        self.assertIn('Depends: update-aura (= ${source:Version}), ${misc:Depends}\n', control)

        maintscript = (SCRIPTS / 'asahi-scripts.maintscript').read_text()
        self.assertIn(
            'rm_conffile /etc/kernel/postinst.d/zz-aurora-update-m1n1 20261023-5~ asahi-scripts\n',
            maintscript,
        )
        self.assertIn(
            'rm_conffile /etc/kernel/postrm.d/zz-aurora-update-m1n1 20261023-5~ asahi-scripts\n',
            maintscript,
        )

        rules = (SCRIPTS / 'rules').read_text()
        self.assertIn('PKG := debian/update-aura\n', rules)
        self.assertIn('install -Dm755 debian/update-aura.sh $(PKG)/usr/bin/update-aura', rules)
        self.assertIn('rm -f $(PKG)/usr/bin/asahi-diagnose $(PKG)/usr/bin/asahi-fwupdate', rules)
        self.assertIn(
            '$(PKG)/usr/lib/udev/hwdb.d/65-autosuspend-override-aurora-sdhci.hwdb',
            rules,
        )
        self.assertIn('ln -s update-aura $(PKG)/usr/bin/update-m1n1', rules)
        self.assertIn(
            'install -Dm755 debian/zz-aurora-update-aura $(PKG)/etc/kernel/postinst.d/zz-aurora-update-aura',
            rules,
        )
        self.assertIn(
            'install -Dm755 debian/zz-aurora-update-aura $(PKG)/etc/kernel/postrm.d/zz-aurora-update-aura',
            rules,
        )
        self.assertIn(
            'dh_installsystemd -pupdate-aura --no-start --no-stop-on-upgrade '
            'aurora-stage2-commit.service aurora-stage2-guard.timer',
            rules,
        )

        triggers = (SCRIPTS / 'update-aura.triggers').read_text()
        self.assertIn('interest-noawait /usr/lib/aurora-boot\n', triggers)
        self.assertIn('interest-noawait /usr/lib/asahi-boot\n', triggers)
        commit_launcher = (SCRIPTS / 'aurora-stage2-commit').read_text()
        self.assertIn('python3 /usr/libexec/aurora/bootchain_debian.py --wait-probe || exit', commit_launcher)
        self.assertIn('exec /usr/bin/update-aura "$@"', commit_launcher)
        self.assertIn('/usr/bin/update-aura', (SCRIPTS / 'zz-aurora-update-aura').read_text())
        self.assertIn('update-aura', (SCRIPTS / 'update-aura.postinst').read_text())
        self.assertIn('exec 9>/run/lock/update-aura.lock', (SCRIPTS / 'update-aura.sh').read_text())
        self.assertIn('exec 8>/run/lock/update-m1n1.lock', (SCRIPTS / 'update-aura.sh').read_text())
        self.assertIn('update-aura (>= 20261023-5)', (FIRMWARE / 'debian/control').read_text())
        aura_control = (ROOT / 'packages/aura/debian/control').read_text()
        self.assertIn('update-aura (>= 20261023-5)', aura_control)
        self.assertNotIn('asahi-scripts', aura_control)
        boot_control = (ROOT / 'packages/aurora-boot/debian/control').read_text()
        self.assertIn('update-aura,', boot_control)
        self.assertNotIn('asahi-scripts', boot_control)
        build_image = (ROOT / 'scripts/build-image').read_text()
        self.assertIn('aura uboot-aurora update-aura ', build_image)
        self.assertIn('for package in alsa-ucm-conf-aurora aurora-audio linux-image-aurora update-aura;', build_image)
        self.assertIn('for package in alsa-ucm-conf-asahi asahi-audio asahi-scripts sddm;', build_image)
        self.assertIn('chroot "$mountroot" update-aura /boot/efi/m1n1/boot.bin', build_image)

    def test_update_aura_prefers_aurora_paths_with_legacy_fallback(self):
        script = (SCRIPTS / 'update-aura.sh').read_text()
        body = script[:script.index('# Unset means the newest installed kernel')]

        def eval_cfg(setup, env=None):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                setup(root)
                rewritten = (body
                             .replace('/etc/default/', f'{root}/etc/default/')
                             .replace('/etc/aura.conf', f'{root}/etc/aura.conf')
                             .replace('/etc/m1n1.conf', f'{root}/etc/m1n1.conf')
                             .replace('/usr/lib/aurora-boot/', f'{root}/usr/lib/aurora-boot/')
                             .replace('/usr/lib/asahi-boot/', f'{root}/usr/lib/asahi-boot/'))
                probe = rewritten + '\nprintf "%s\\n%s\\n%s\\n" "$M1N1" "$U_BOOT" "$CONFIG"\n'
                clean_env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin')}
                if env:
                    clean_env.update(env)
                res = subprocess.run(['bash', '-c', probe], capture_output=True, text=True, env=clean_env)
                return res, root

        def setup_both(root):
            for rel, data in (
                ('usr/lib/aurora-boot/aura.bin', b'AURA-NEW'),
                ('usr/lib/aurora-boot/u-boot-nodtb.bin', b'UBOOT-NEW'),
                ('usr/lib/asahi-boot/m1n1.bin', b'AURA-OLD'),
                ('usr/lib/asahi-boot/u-boot-nodtb.bin', b'UBOOT-OLD'),
                ('etc/aura.conf', b'new=1\n'),
                ('etc/m1n1.conf', b'old=1\n'),
            ):
                dst = root / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(data)

        res, root = eval_cfg(setup_both)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.splitlines(), [
            f'{root}/usr/lib/aurora-boot/aura.bin',
            f'{root}/usr/lib/aurora-boot/u-boot-nodtb.bin',
            f'{root}/etc/aura.conf',
        ])

        def setup_legacy_and_degenerate(root):
            (root / 'usr/lib/aurora-boot').mkdir(parents=True)
            (root / 'usr/lib/aurora-boot/aura.bin').write_bytes(b'')
            (root / 'usr/lib/aurora-boot/u-boot-nodtb.bin').mkdir()
            (root / 'usr/lib/asahi-boot').mkdir(parents=True)
            (root / 'usr/lib/asahi-boot/m1n1.bin').write_bytes(b'AURA-OLD')
            (root / 'usr/lib/asahi-boot/u-boot-nodtb.bin').write_bytes(b'UBOOT-OLD')
            (root / 'etc').mkdir(parents=True)
            (root / 'etc/m1n1.conf').write_bytes(b'old=1\n')

        res, root = eval_cfg(setup_legacy_and_degenerate)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.splitlines(), [
            f'{root}/usr/lib/asahi-boot/m1n1.bin',
            f'{root}/usr/lib/asahi-boot/u-boot-nodtb.bin',
            f'{root}/etc/m1n1.conf',
        ])

        def setup_override(root):
            (root / 'etc/default').mkdir(parents=True)
            (root / 'etc/default/update-m1n1').write_text('M1N1=/old.bin\nM1N1_UPDATE_DISABLED=1\n')
            (root / 'etc/default/update-aura').write_text('AURA=/new.bin\nAURA_UPDATE_DISABLED=\n')

        res, _ = eval_cfg(setup_override)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.splitlines()[0], '/new.bin')

    def test_update_aura_serializes_with_legacy_m1n1_lock(self):
        script = (SCRIPTS / 'update-aura.sh').read_text()
        start = script.index('mkdir -p /run/lock\n')
        end = script.index('mounted=false\n')
        lock_block = script[start:end]

        with tempfile.TemporaryDirectory() as tmp:
            lock_dir = Path(tmp) / 'run/lock'
            probe = lock_block.replace('/run/lock', str(lock_dir)) + 'printf "ACQUIRED\\n"\n'
            # Uncontended: acquires lock(s) cleanly.
            res = subprocess.run(['bash', '-euo', 'pipefail', '-c', probe],
                                 capture_output=True, text=True, timeout=5)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stdout.strip(), 'ACQUIRED')

            # Contended against either the new lock or the legacy lock held by an
            # in-flight pre-upgrade updater: must block rather than run concurrently.
            for held_name in ('update-aura.lock', 'update-m1n1.lock'):
                with self.subTest(held=held_name):
                    held_path = lock_dir / held_name
                    held_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(held_path, 'wb') as fh:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                        try:
                            with self.assertRaises(subprocess.TimeoutExpired):
                                subprocess.run(['bash', '-euo', 'pipefail', '-c', probe],
                                               capture_output=True, text=True, timeout=0.3)
                        finally:
                            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    def test_update_aura_forwards_retry_and_allow_downgrade(self):
        script = (SCRIPTS / 'update-aura.sh').read_text()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lock_dir = root / 'run/lock'
            target = root / 'esp/m1n1/boot.bin'
            target.parent.mkdir(parents=True)
            stub = root / 'stub_bootchain.py'
            stub.write_text('import sys; print("ARGS=" + " ".join(sys.argv[1:]))\n')
            rewritten = root / 'update-aura.sh'
            rewritten.write_text(script.replace('/run/lock', str(lock_dir)))
            rewritten.chmod(0o755)
            env = {
                'PATH': os.environ.get('PATH', '/usr/bin:/bin'),
                'AURORA_BOOTCHAIN': str(stub),
                'TARGET': str(target),
            }
            for cli, expected in (
                (['--retry'], 'ARGS=--retry'),
                (['--allow-downgrade', '--retry'], 'ARGS=--allow-downgrade --retry'),
                (['--commit'], 'ARGS=--commit'),
                (['--guard'], 'ARGS=--guard'),
                (['--wait-probe'], 'ARGS=--wait-probe'),
            ):
                with self.subTest(cli=cli):
                    res = subprocess.run(['bash', str(rewritten), *cli],
                                         capture_output=True, text=True, env=env, timeout=5)
                    self.assertEqual(res.returncode, 0, res.stderr)
                    self.assertEqual(res.stdout.strip(), expected)

            for bad_cli in (
                ['--unknown-flag'],
                ['--allow-downgrade', '--wait-probe'],
                ['--allow-downgrade', '--commit'],
                ['--allow-downgrade', '--guard'],
                ['--wait-probe', 'extra'],
            ):
                with self.subTest(bad_cli=bad_cli):
                    bad = subprocess.run(['bash', str(rewritten), *bad_cli],
                                         capture_output=True, text=True, env=env, timeout=5)
                    self.assertEqual(bad.returncode, 2)

            # --wait-probe must dispatch before acquiring either lock or mounting the ESP,
            # so aurora-stage2-guard can take the locks while a trial boot is waiting.
            lock_dir.mkdir(parents=True, exist_ok=True)
            with open(lock_dir / 'update-aura.lock', 'wb') as fh_new, \
                 open(lock_dir / 'update-m1n1.lock', 'wb') as fh_old:
                fcntl.flock(fh_new.fileno(), fcntl.LOCK_EX)
                fcntl.flock(fh_old.fileno(), fcntl.LOCK_EX)
                try:
                    no_target_env = {
                        'PATH': os.environ.get('PATH', '/usr/bin:/bin'),
                        'AURORA_BOOTCHAIN': str(stub),
                    }
                    res = subprocess.run(['bash', str(rewritten), '--wait-probe'],
                                         capture_output=True, text=True, env=no_target_env, timeout=2)
                    self.assertEqual(res.returncode, 0, res.stderr)
                    self.assertEqual(res.stdout.strip(), 'ARGS=--wait-probe')
                finally:
                    fcntl.flock(fh_old.fileno(), fcntl.LOCK_UN)
                    fcntl.flock(fh_new.fileno(), fcntl.LOCK_UN)

    def test_aurora_stage2_commit_waits_for_probe_before_commit(self):
        launcher = (SCRIPTS / 'aurora-stage2-commit').read_text()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = root / 'calls.log'
            stub_bootchain = root / 'bootchain_debian.py'
            stub_bootchain.write_text(
                'import os, sys\n'
                f'with open({str(log)!r}, "a") as fh:\n'
                '    fh.write("bootchain " + " ".join(sys.argv[1:]) + "\\n")\n'
                'sys.exit(int(os.environ.get("WAIT_PROBE_RC", "0")))\n'
            )
            stub_updater = root / 'update-aura'
            stub_updater.write_text(
                '#!/bin/sh\n'
                f'printf "update-aura %s\\n" "$*" >> "{log}"\n'
            )
            stub_updater.chmod(0o755)
            rewritten = root / 'aurora-stage2-commit'
            rewritten.write_text(
                launcher
                .replace('/usr/libexec/aurora/bootchain_debian.py', str(stub_bootchain))
                .replace('/usr/bin/update-aura', str(stub_updater))
            )
            rewritten.chmod(0o755)

            # Default invocation waits for probe before committing.
            res = subprocess.run(['sh', str(rewritten)], capture_output=True, text=True, timeout=5)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(log.read_text().splitlines(), [
                'bootchain --wait-probe',
                'update-aura --commit',
            ])

            # Non-commit mode (e.g. --guard) skips --wait-probe.
            log.unlink()
            res = subprocess.run(['sh', str(rewritten), '--guard'], capture_output=True, text=True, timeout=5)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(log.read_text().splitlines(), [
                'update-aura --guard',
            ])

            # Failed --wait-probe aborts before invoking update-aura --commit.
            log.unlink()
            res = subprocess.run(['sh', str(rewritten)],
                                 env=dict(os.environ, WAIT_PROBE_RC='1'),
                                 capture_output=True, text=True, timeout=5)
            self.assertEqual(res.returncode, 1)
            self.assertEqual(log.read_text().splitlines(), [
                'bootchain --wait-probe',
            ])


if __name__ == '__main__':
    unittest.main()
