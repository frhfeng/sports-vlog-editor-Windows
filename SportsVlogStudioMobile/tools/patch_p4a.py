"""Patch a python-for-android checkout so the app fits Android 16KB-page devices.

- Moves the Python site-packages bundle from jniLibs (fake libpybundle.so, not an ELF)
  into APK assets/pybundle.tar and teaches PythonUtil/AssetExtract to read it from assets.
"""
import os
import sys

ROOT = sys.argv[1]


def patch(rel, old, new):
    p = os.path.join(ROOT, rel)
    s = open(p, encoding="utf-8").read()
    if old not in s:
        raise SystemExit("patch anchor not found in %s: %r" % (rel, old[:80]))
    s = s.replace(old, new, 1)
    open(p, "w", encoding="utf-8", newline="\n").write(s)
    print("patched", rel)


patch(
    "pythonforandroid/bootstraps/common/build/build.py",
    '''        if args.private or args.launcher:
            for arch in get_dist_info_for("archs"):
                libs_dir = f"libs/{arch}"
                make_tar(
                    join(libs_dir, "libpybundle.so"),
                    [f"_python_bundle__{arch}"],
                    byte_compile_python=args.byte_compile_python,
                    optimize_python=args.optimize_python,
                )
''',
    '''        if args.private or args.launcher:
            make_tar(
                join(assets_dir, "pybundle.tar"),
                [f"_python_bundle__{arch}" for arch in get_dist_info_for("archs")],
                byte_compile_python=args.byte_compile_python,
                optimize_python=args.optimize_python,
            )
''',
)

patch(
    "pythonforandroid/bootstraps/common/build/src/main/java/org/kivy/android/PythonUtil.java",
    '''            if (!ae.extractTar(resource + ".so", target.getAbsolutePath(), "pybundle")) {''',
    '''            if (!ae.extractTar(resource + ".tar", target.getAbsolutePath(), "private")) {''',
)

patch(
    "pythonforandroid/bootstraps/sdl2/build/src/main/java/org/kivy/android/PythonActivity.java",
    '''                    getApplicationInfo().nativeLibraryDir + "/" + "libpybundle",''',
    '''                    "pybundle",''',
)
# 4) allow source distributions for pure-Python modules that publish no wheel (e.g. fitparse)
patch(
    "pythonforandroid/build.py",
    """            '--target', ctx.get_site_packages_dir(arch),
            '--upgrade', '--ignore-installed', '--no-deps',
            '--disable-pip-version-check', '--only-binary=:all:',
""",
    """            '--target', ctx.get_site_packages_dir(arch),
            '--upgrade', '--ignore-installed', '--no-deps',
            '--disable-pip-version-check',
""",
)

print("p4a patched OK")
