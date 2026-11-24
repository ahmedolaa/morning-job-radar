' Starts run_radar.cmd with no console window (so it can't be closed by
' accident), waits for it to finish, and returns its exit code to Task Scheduler.
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)
WScript.Quit sh.Run("cmd.exe /c """ & here & "\run_radar.cmd""", 0, True)
