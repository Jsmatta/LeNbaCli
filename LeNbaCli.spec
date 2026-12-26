# added this so the one-file build can load the historical records alongside the Python modules.
analysis = Analysis(
    ["LeNbaCli"],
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
