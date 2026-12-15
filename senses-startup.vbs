' Starts the Senses panel service at logon with no console window (copy to the Startup folder as senses.vbs).
Set sh = CreateObject("WScript.Shell")
cmd = sh.ExpandEnvironmentStrings("%USERPROFILE%") & "\.freehand\bin\senses.cmd"
sh.Run """" & cmd & """ up", 0, False
