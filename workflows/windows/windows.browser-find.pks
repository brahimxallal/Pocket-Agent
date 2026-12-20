# name: windows.browser-find
# os: windows
# description: Open Find in the focused browser page. Inspect the search field before entering a phrase.
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os windows
KEY ctrl+f
EXPECT EXACT "Find in page|Rechercher dans la page|Find in document|Rechercher dans le document" WITHIN 1500
