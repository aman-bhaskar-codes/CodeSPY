# VSC-6: the terminal in the VS Code shell

Status: **partial**. VS Code's Terminal view now connects to the session's own shell; the plan's read-only agent terminals, signals and the terminal spec are not done.

## The defect and the fix
The workbench's terminal backend (`frontend/src/vscode/terminal/backend.ts`) still used the VSC-0 spike's hard-coded session id (`SPIKE_SESSION`), so every terminal asked the server for a session that did
not exist and the Terminal view showed "The connection to the terminal was lost. The shell has ended." The backend now takes the session from the address (`?session=`), the same source the file systems and
the agent use. With no session open it says "Open an agent session to use a terminal: it runs in that session's sandbox." instead of failing silently.

## Driven live (local API, fake sandbox shell, workbench dev server)
Opening the Terminal panel on a session connected (the server logged the WebSocket for the real session id as accepted and open); typing `echo hello` showed the keystrokes echoed back by the sandbox's fake shell;
resizing the panel showed the size hint "92 x 46", so resize reaches the server. The local demo's shell only echoes what it is given, so running a real command was not possible.

## Not done
- A real shell: the Docker sandbox's terminal was not exercised from the workbench (the same server route and client as the classic shell's terminal).
- Signals (Ctrl+C is a keystroke and works as one; `sendSignal` is still a no-op), clearing the buffer, and a shell profile list limited to the session's sandbox.
- Agent commands as read-only terminal tabs (the Agent Output view shows them instead); the `terminal.spec` test; reconnecting a terminal after the page reloads (a reload starts a new shell).
- The panel starts small in a short window; the Terminal view must be maximised to see more than a line.
