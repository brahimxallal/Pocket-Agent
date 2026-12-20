# name: windows.task-manager
# os: windows
# description: Open Windows Task Manager without changing any process
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os windows
KEY ctrl+shift+esc
EXPECT "Task Manager|Gestionnaire des tâches" WITHIN 5000 ELSE STOP
