# Painted scene fixtures

Five tavern backgrounds in the flat gouache "VGA adventure" style, made with an image
model by the repository owner and resized to 2560x1440 (JPEG q85).
`tavern-n1` came from a refined style prompt; `tavern-t1..t4` are earlier versions.

`baseline.json` holds the `pw check` numbers of each scene at 320x180 / 128 colours.
`tests/scenes/test_painted_regression.py` fails when one gets worse. After a change that
improves them on purpose, rewrite it with `PW_UPDATE_SCENE_BASELINE=1 uv run pytest tests/scenes`.
