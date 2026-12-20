# name: gnome.terminal
# os: linux
# description: Open a GNOME or Fedora terminal through the application search
# params:
# verified: synthetic parse only, not run on a target
# Prompt matching is a heuristic; a stray OCR glyph can match.

REQUIRE os linux
KEY gui
TYPE terminal
EXPECT "Terminal|Console" IN top WITHIN 12000 ELSE STOP
KEY enter
# A title alone does not establish that the shell is ready for input.
EXPECT STABLE WITHIN 12000 ELSE STOP
EXPECT "$|#|>" WITHIN 12000 ELSE STOP
