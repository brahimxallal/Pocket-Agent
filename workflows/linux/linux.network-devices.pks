# name: linux.network-devices
# os: linux
# description: Read NetworkManager device connection status using nmcli device status
# params:
# verified: synthetic parse only, not run on a target

REQUIRE os linux
CALL gnome.terminal
TYPELN nmcli device status
WAIT 1000
EXPECT STABLE WITHIN 12000 ELSE STOP
READ AS network_devices
