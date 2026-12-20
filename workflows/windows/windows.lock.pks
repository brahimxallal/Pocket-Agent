# name: windows.lock
# os: windows
# description: Lock the Windows session using Win L; never unlock or type credentials
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os windows
KEY gui+l
EXPECT "Sign in|Se connecter|Windows spotlight|À la une Windows" WITHIN 5000 ELSE STOP
