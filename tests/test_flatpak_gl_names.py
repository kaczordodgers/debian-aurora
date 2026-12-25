"""aurora-flatpak-gl takes Mesa's Vulkan names before and after the rename.

Mesa renames libvulkan_asahi.so to libvulkan_aurora.so, asahi_icd.aarch64.json
to aurora_icd.aarch64.json and 00-hk-defaults.conf to 00-borealis-defaults.conf.
The payload check accepts either set, and the Flatpak override names the ICD
the installed extension ships.
"""
import importlib.util
import json
import os
from pathlib import Path
import resource
import signal
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GL_DIR = ROOT / 'packages/aurora-flatpak-gl/debian/gl'
WRAPPER = GL_DIR / 'aurora-flatpak-gl'
COMMIT = '932669a560f' + '0' * 29
AARCH64 = b'\x7fELF\x02\x01' + bytes(12) + struct.pack('<H', 183) + bytes(8)
GL = '/usr/lib/aarch64-linux-gnu/GL'
ID = 'org.freedesktop.Platform.GL.aurora'


def load_validator():
    spec = importlib.util.spec_from_file_location('validate_repository', GL_DIR / 'validate-repository.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def vk_line(icd, *, masked=True):
    if icd == 'aurora_icd.aarch64.json' and masked:
        return (f'VK_DRIVER_FILES={GL}/vulkan/icd.d/aurora_icd.aarch64.json:'
                f'{GL}/vulkan/icd.d/asahi_icd.aarch64.json:{GL}/vulkan/icd.d/lvp_icd.aarch64.json')
    return f'VK_DRIVER_FILES={GL}/vulkan/icd.d/{icd}:{GL}/vulkan/icd.d/lvp_icd.aarch64.json'


class BuildDependencies(unittest.TestCase):
    def test_flatpak_gl_supplies_wayland_protocols_before_mesa(self):
        manifest = (GL_DIR / 'org.freedesktop.Platform.GL.aurora.yml.in').read_text()
        before, mesa = manifest.split('  - name: mesa\n')
        self.assertIn('-Dplatforms=x11,wayland', mesa)
        self.assertIn('/GL/aurora/share/pkgconfig', before)
        modules = before.split('  - name: ')[1:]
        matches = [m for m in modules if m.startswith('wayland-protocols\n')]
        self.assertEqual(len(matches), 1)
        protocols = matches[0]
        self.assertIn('-Dtests=false', protocols)
        self.assertIn('wayland-protocols-1.50.tar.xz', protocols)
        self.assertRegex(protocols, r'sha256: [0-9a-f]{64}\n')
        self.assertIn("cleanup: ['*']", protocols)


class PayloadNames(unittest.TestCase):
    def payload(self, root, vulkan, icd, defaults):
        def write(name, data):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(data if isinstance(data, bytes) else data.encode())
        write('.aurora-mesa-commit', COMMIT + '\n')
        for name in ('libvulkan_lvp.so', 'libEGL_mesa.so.0', 'libGLX_mesa.so.0', 'libLLVM.so.22.1',
                     'dri/aurora_dri.so', 'dri/asahi_dri.so', 'dri/zink_dri.so', 'dri/swrast_dri.so',
                     'dri/v4l2_request_drv_video.so', 'dri/aurora_drv_video.so',
                     'dri/aurora-agx_drv_video.so', 'dri/asahi_drv_video.so'):
            write('lib/' + name, AARCH64)
        (root / 'lib/mesa').mkdir()
        for name in ('libgbm.so.1', 'libgallium-27.so'):
            write('lib/' + name, AARCH64)
        for name in ('libEGL_mesa.so.0', 'libGLX_mesa.so.0', 'libgbm.so.1', 'libgallium-27.so'):
            (root / 'lib/mesa' / name).symlink_to('../' + name)
        write('lib/' + vulkan, AARCH64 + f'Aurora (git-{COMMIT[:10]}), Borealis'.encode())
        for path, library in ((f'vulkan/icd.d/{icd}', vulkan),
                              ('vulkan/icd.d/lvp_icd.aarch64.json', 'libvulkan_lvp.so'),
                              ('glvnd/egl_vendor.d/50_mesa.json', 'libEGL_mesa.so.0')):
            write(path, json.dumps({'ICD': {'library_path': library}}))
        if icd == 'aurora_icd.aarch64.json':
            write('vulkan/icd.d/asahi_icd.aarch64.json',
                  json.dumps({'comment': 'Masked by org.freedesktop.Platform.GL.aurora'}) + '\n')
        write(f'share/drirc.d/{defaults}', 'hk_report_honeykrisp_driver_id')

    def test_priority_cannot_override_unrelated_libraries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.payload(root, 'libvulkan_asahi.so', 'asahi_icd.aarch64.json', '00-hk-defaults.conf')
            (root / 'lib/mesa/libLLVM.so.22.1').symlink_to('../libLLVM.so.22.1')
            with self.assertRaisesRegex(ValueError, 'priority'):
                load_validator().validate_payload(root, COMMIT)

    def test_old_and_new_names_validate(self):
        validator = load_validator()
        for names in (('libvulkan_aurora.so', 'aurora_icd.aarch64.json', '00-borealis-defaults.conf'),
                      ('libvulkan_asahi.so', 'asahi_icd.aarch64.json', '00-hk-defaults.conf')):
            with self.subTest(names=names), tempfile.TemporaryDirectory() as tmp:
                self.payload(Path(tmp), *names)
                validator.validate_payload(tmp, COMMIT)

    def test_new_names_without_shadow_mask_are_refused(self):
        validator = load_validator()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.payload(root, 'libvulkan_aurora.so', 'aurora_icd.aarch64.json', '00-borealis-defaults.conf')
            (root / 'vulkan/icd.d/asahi_icd.aarch64.json').unlink()
            with self.assertRaisesRegex(ValueError, 'shadow mask'):
                validator.validate_payload(tmp, COMMIT)

    def test_icd_must_select_its_own_driver(self):
        validator = load_validator()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.payload(root, 'libvulkan_aurora.so', 'aurora_icd.aarch64.json', '00-borealis-defaults.conf')
            (root / 'lib/libvulkan_asahi.so').write_bytes(AARCH64)
            (root / 'vulkan/icd.d/aurora_icd.aarch64.json').write_text(
                json.dumps({'ICD': {'library_path': 'libvulkan_asahi.so'}}))
            with self.assertRaisesRegex(ValueError, 'wrong driver'):
                validator.validate_payload(tmp, COMMIT)

    def test_missing_defaults_are_refused(self):
        validator = load_validator()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.payload(root, 'libvulkan_aurora.so', 'aurora_icd.aarch64.json', '00-borealis-defaults.conf')
            (root / 'share/drirc.d/00-borealis-defaults.conf').unlink()
            with self.assertRaisesRegex(ValueError, 'none of'):
                validator.validate_payload(tmp, COMMIT)

    def test_mismatched_branch_icd_names_are_refused(self):
        import shutil
        validator = load_validator()
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            for branch, names in (
                ('25.08', ('libvulkan_asahi.so', 'asahi_icd.aarch64.json', '00-hk-defaults.conf')),
                ('26.08', ('libvulkan_aurora.so', 'aurora_icd.aarch64.json', '00-borealis-defaults.conf')),
            ):
                tree = repo / branch
                self.payload(tree / 'files', *names)
                (tree / 'metadata').write_text(
                    f'[Runtime]\nname={validator.ID}\n'
                    f'[ExtensionOf]\nref=runtime/org.freedesktop.Platform/aarch64/{branch}\npriority=10\n')
                (repo / f'aurora-mesa-commit.{branch}').write_text(COMMIT)
            def checkout(ref, tree):
                shutil.copytree(repo / ref.rsplit('/', 1)[1], tree, symlinks=True)
            with self.assertRaisesRegex(ValueError, 'disagree on the Vulkan ICD name'):
                validator.validate(repo, COMMIT, checkout)


FLATPAK = '''#!/bin/bash
t=$TEST_ROOT
case $1 in
remotes) cat "$t/remotes" ;;
remote-add) echo "${@: -2:1}" >> "$t/remotes" ;;
remote-modify|pin|uninstall|remote-delete) ;;
install)
  ref=${@: -1}
  [ "${FAKE_FLATPAK_FAIL:-}" = install ] && exit 1
  [ "${FAKE_FLATPAK_FAIL_REF:-}" = "$ref" ] && exit 1
  b=${ref##*/}
  [ -d "$t/deploy/$b" ] || mkdir -p "$t/deploy/$b"
  grep -qxF "org.freedesktop.Platform.GL.aurora/aarch64/$b" "$t/installed" 2>/dev/null || \
    echo "org.freedesktop.Platform.GL.aurora/aarch64/$b" >> "$t/installed" ;;
list)
  [ "${FAKE_FLATPAK_FAIL:-}" = list ] && exit 1
  [ -f "$t/installed" ] && cat "$t/installed" || true ;;
info)
  [ "${FAKE_FLATPAK_FAIL:-}" = info ] && exit 1
  [[ $2 == --system && $3 == --show-location && $4 == runtime/*/aarch64/* ]] || exit 2
  b=${4##*/}
  [ -d "$t/deploy/$b" ] || exit 1
  echo "$t/deploy/$b" ;;
override)
  [[ $2 == --system && $3 == --env=* ]] || exit 2
  line=${3#--env=}; key=${line%%=*}; f=$AURORA_FLATPAK_GL_OVERRIDES
  [ -f "$f" ] || echo '[Environment]' > "$f"
  grep -v "^$key=" "$f" > "$f.tmp" || true
  echo "$line" >> "$f.tmp"; mv "$f.tmp" "$f" ;;
*) exit 2 ;;
esac
'''


class WrapperNames(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / f'repo/objects').mkdir(parents=True)
        (self.root / f'repo/refs/heads/runtime/{ID}/aarch64').mkdir(parents=True)
        (self.root / f'repo/refs/heads/runtime/{ID}/aarch64/25.08').write_text('0' * 64)
        (self.root / 'remotes').write_text('flathub\n')
        bin_dir = self.root / 'bin'
        bin_dir.mkdir()
        (bin_dir / 'flatpak').write_text(FLATPAK)
        (bin_dir / 'flatpak').chmod(0o755)
        self.overrides = self.root / 'global'
        self.env = dict(os.environ, PATH=f'{bin_dir}:{os.environ["PATH"]}', TEST_ROOT=str(self.root),
                        AURORA_FLATPAK_GL_REPO=str(self.root / 'repo'),
                        AURORA_FLATPAK_GL_OVERRIDES=str(self.overrides))

    def deploy(self, icd, branch='25.08', *, masked=True):
        icd_dir = self.root / f'deploy/{branch}/files/vulkan/icd.d'
        for old in icd_dir.glob('*') if icd_dir.exists() else ():
            old.unlink()
        icd_dir.mkdir(parents=True, exist_ok=True)
        lib = 'libvulkan_aurora.so' if icd == 'aurora_icd.aarch64.json' else 'libvulkan_asahi.so'
        (icd_dir / icd).write_text(json.dumps({'file_format_version': '1.0.0', 'ICD': {'library_path': lib}}))
        if icd == 'aurora_icd.aarch64.json' and masked:
            (icd_dir / 'asahi_icd.aarch64.json').write_text(
                json.dumps({'comment': 'Masked by org.freedesktop.Platform.GL.aurora'}) + '\n')
        inst = self.root / 'installed'
        ref = f'{ID}/aarch64/{branch}'
        lines = inst.read_text().splitlines() if inst.exists() else []
        if ref not in lines:
            lines.append(ref)
            inst.write_text('\n'.join(lines) + '\n')

    def run_wrapper(self, command, *, expect_rc=0):
        result = subprocess.run(['bash', str(WRAPPER), command], env=self.env, capture_output=True, text=True)
        if expect_rc is not None:
            self.assertEqual(result.returncode, expect_rc, result.stderr)
        return result

    def vk(self):
        return [line for line in self.overrides.read_text().splitlines() if line.startswith('VK_DRIVER_FILES=')]

    def test_loader_priority_and_admin_override(self):
        self.deploy('asahi_icd.aarch64.json')
        gl = '/usr/lib/aarch64-linux-gnu/GL'
        self.run_wrapper('enable')
        lines = self.overrides.read_text().splitlines()
        self.assertIn(f'LD_LIBRARY_PATH={gl}/aurora/lib/mesa:/app/lib', lines)
        self.assertTrue(any(line.startswith(f'LIBGL_DRIVERS_PATH={gl}/aurora/lib/dri:{gl}/lib/dri')
                            for line in lines))
        self.overrides.write_text('[Environment]\nLD_LIBRARY_PATH=/custom\nLIBGL_DRIVERS_PATH=/custom/dri\n')
        self.run_wrapper('enable')
        lines = self.overrides.read_text().splitlines()
        for key, value in [('LD_LIBRARY_PATH', '/custom'), ('LIBGL_DRIVERS_PATH', '/custom/dri')]:
            self.assertEqual([line for line in lines if line.startswith(key + '=')], [key + '=' + value])

    def test_override_names_the_installed_icd(self):
        for icd in ('aurora_icd.aarch64.json', 'asahi_icd.aarch64.json'):
            with self.subTest(icd=icd):
                self.overrides.unlink(missing_ok=True)
                self.deploy(icd)
                self.run_wrapper('enable')
                self.assertEqual(self.vk(), [vk_line(icd)])

    def test_renamed_icd_replaces_the_packaged_line_after_an_upgrade(self):
        self.deploy('asahi_icd.aarch64.json')
        self.run_wrapper('enable')
        self.deploy('aurora_icd.aarch64.json')
        self.run_wrapper('enable')
        self.assertEqual(self.vk(), [vk_line('aurora_icd.aarch64.json')])

    def test_partial_upgrade_both_orders_yield_one_hardware_icd_across_all_layouts(self):
        (self.root / f'repo/refs/heads/runtime/{ID}/aarch64/26.08').write_text('0' * 64)
        gl_default = {'asahi_icd.aarch64.json': {'file_format_version': '1.0.0', 'ICD': {'library_path': 'default.so'}}}
        for failed_branch, updated_branch in (('25.08', '26.08'), ('26.08', '25.08')):
            with self.subTest(failed=failed_branch, updated=updated_branch):
                self.deploy('asahi_icd.aarch64.json', failed_branch)
                self.deploy('aurora_icd.aarch64.json', updated_branch)
                self.overrides.write_text(f'[Environment]\n{vk_line("asahi_icd.aarch64.json")}\n')
                self.env['FAKE_FLATPAK_FAIL_REF'] = f'runtime/{ID}/aarch64/{failed_branch}'
                result = self.run_wrapper('enable', expect_rc=None)
                self.assertNotEqual(result.returncode, 0)
                expected = vk_line('aurora_icd.aarch64.json')
                self.assertEqual(self.vk(), [expected])
                selected = [Path(p).name for p in expected.split('=', 1)[1].split(':')
                            if not p.endswith('lvp_icd.aarch64.json')]
                def load_branch(b):
                    d = self.root / f'deploy/{b}/files/vulkan/icd.d'
                    return {p.name: json.loads(p.read_text()) for p in d.glob('*.json')}
                def active_hw(merged):
                    return [n for n in selected if n in merged and 'ICD' in merged[n]]
                # 1. Default GL.aurora + GL.default on upgraded branch -> 1 hw ICD (Borealis)
                self.assertEqual(active_hw({**gl_default, **load_branch(updated_branch)}), ['aurora_icd.aarch64.json'])
                # 2. Explicit FLATPAK_GL_DRIVERS=aurora on upgraded branch -> 1 hw ICD (Borealis)
                self.assertEqual(active_hw(load_branch(updated_branch)), ['aurora_icd.aarch64.json'])
                # 3. Un-updated GL.aurora + GL.default -> 1 hw ICD (legacy GL.aurora)
                self.assertEqual(active_hw({**gl_default, **load_branch(failed_branch)}), ['asahi_icd.aarch64.json'])
                # 4. GL.default-only older runtime (24.08) -> 1 hw ICD (GL.default)
                self.assertEqual(active_hw(gl_default), ['asahi_icd.aarch64.json'])
                self.env.pop('FAKE_FLATPAK_FAIL_REF')
                self.deploy('aurora_icd.aarch64.json', failed_branch)
                self.run_wrapper('enable')
                self.assertEqual(self.vk(), [expected])

    def test_partial_upgrade_unmasked_mixed_preserves_existing_override(self):
        (self.root / f'repo/refs/heads/runtime/{ID}/aarch64/26.08').write_text('0' * 64)
        self.deploy('asahi_icd.aarch64.json', '25.08')
        self.deploy('aurora_icd.aarch64.json', '26.08', masked=False)
        self.overrides.write_text(f'[Environment]\n{vk_line("asahi_icd.aarch64.json")}\n')
        result = self.run_wrapper('enable', expect_rc=None)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.vk(), [vk_line('asahi_icd.aarch64.json')])

    def test_failed_location_query_preserves_existing_override(self):
        (self.root / f'repo/refs/heads/runtime/{ID}/aarch64/26.08').write_text('0' * 64)
        self.deploy('asahi_icd.aarch64.json', '25.08')
        self.deploy('asahi_icd.aarch64.json', '26.08')
        self.run_wrapper('enable')
        self.assertEqual(self.vk(), [vk_line('asahi_icd.aarch64.json')])
        self.env['FAKE_FLATPAK_FAIL'] = 'info'
        result = self.run_wrapper('enable', expect_rc=None)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.vk(), [vk_line('asahi_icd.aarch64.json')])

    def test_zero_installed_branches_after_failed_install_writes_no_override(self):
        self.env['FAKE_FLATPAK_FAIL'] = 'install'
        result = self.run_wrapper('enable', expect_rc=None)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.overrides.exists())

    def test_administrator_choice_is_kept(self):
        self.deploy('aurora_icd.aarch64.json')
        self.overrides.write_text('[Environment]\nVK_DRIVER_FILES=/custom.json\n')
        self.run_wrapper('enable')
        self.assertEqual(self.vk(), ['VK_DRIVER_FILES=/custom.json'])

    def test_disable_removes_either_packaged_line(self):
        for line in (vk_line('aurora_icd.aarch64.json', masked=True),
                     vk_line('aurora_icd.aarch64.json', masked=False),
                     vk_line('asahi_icd.aarch64.json')):
            with self.subTest(line=line):
                self.deploy('aurora_icd.aarch64.json')
                self.overrides.write_text(f'[Environment]\n{line}\nKEEP=1\n')
                self.run_wrapper('disable')
                self.assertEqual(self.overrides.read_text(), '[Environment]\nKEEP=1\n')

    def test_disable_keeps_the_link_and_mode_of_the_overrides(self):
        self.deploy('aurora_icd.aarch64.json')
        target = self.root / 'admin-overrides'
        target.write_text(f'[Environment]\n{vk_line("aurora_icd.aarch64.json")}\nKEEP=1\n')
        target.chmod(0o640)
        self.overrides.unlink(missing_ok=True)
        self.overrides.symlink_to(target)
        self.run_wrapper('disable')
        self.assertTrue(self.overrides.is_symlink())
        self.assertEqual(target.read_text(), '[Environment]\nKEEP=1\n')
        self.assertEqual(target.stat().st_mode & 0o777, 0o640)

    def test_disable_keeps_the_overrides_when_the_disk_is_full(self):
        self.deploy('aurora_icd.aarch64.json')
        content = f'[Environment]\n{vk_line("aurora_icd.aarch64.json")}\nKEEP=1\n'
        self.overrides.write_text(content)
        before = sorted(self.root.iterdir())

        def no_space():
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (0, resource.RLIM_INFINITY))

        result = subprocess.run(['bash', str(WRAPPER), 'disable'], env=self.env, preexec_fn=no_space,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.overrides.read_text(), content)
        self.assertEqual(sorted(self.root.iterdir()), before)


if __name__ == '__main__':
    unittest.main()
