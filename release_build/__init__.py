"""Release build definitions (R3, F-01 / F-07): the bundle manifest, the PyInstaller spec, the Inno Setup script, the
frozen entry point, the launcher and the build script. Developer material: never part of a customer build.

Named release_build, not `packaging`, because PyInstaller itself imports the PyPI package `packaging`; a folder of that
name at the checkout's root could shadow it while the spec runs."""
