# added this so the one-file build can load the historical records alongside the Python modules.
analysis = Analysis(
    # use the renamed source file as the entry point
    ["LeNbaCli.py"],
    datas=[
        ("bref_awards.json", "."),
        ("championships.json", "."),
        ("team_finals.json", "."),
    ],
)

executable = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    name="LeNbaCli",
    console=True,
    upx=False,
)
