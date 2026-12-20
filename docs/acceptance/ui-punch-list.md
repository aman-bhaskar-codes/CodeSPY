# UI punch list: the browser-repair demo

Taken from a recorded replay of the browser-repair demo (1280x900, headless Chrome, scripted model,
frames 8 seconds apart). The frames are kept locally under `work/ui-shots/` (not committed).
Ranked by how much each hurts the demo. Items 1, 2, 3, 4 and 6 are fixed (4: a browser check reads as a numbered list of steps in the approval and in the tool card; 6: Always allow says what it covers; 3: a long first message collapses behind Show more), and the cost line says (estimate). Items 1 and 2 are fixed (the Agent view's two parts were laid side by side; they now stack in one full-width column; confirmed in a second recording). The rest are open.

1. **Fixed. The Agent column is too narrow and clips its own content.** At 1280 px the panel is about 290 px
   wide: the header buttons ("Files", "Preview ports") are cut off, the approval card's code and the
   "Always allow" button are cut off, and the message box is truncated on the right. The approval is
   the moment the owner must read, so it must not clip. Fix: let the column take at least 380 px, wrap
   code with `overflow-wrap: anywhere`, and let the button row wrap.
2. **Fixed. "Agent drives" sits in its own left strip.** The switch and its label are squeezed into a narrow
   column beside the panel, so it reads as a different control from the agent. Move it into the panel
   header next to Plan/Act.
3. **Fixed. The prompt fills the panel before the first reply.** The long `/build-full-stack` text pushes the
   composer to the bottom and the header block takes half the height. Show the first message
   collapsed with "Show more".
4. **Fixed. The approval summary is the raw JSON batch.** "Allow run_session_browser_actions?" followed by
   a one-line JSON array is hard to judge. Render the browser batch as a short list
   ("fill Task, click Add task, assert Trial alpha visible, ...").
5. **Fixed (a new port is listed without a pop-up in a dev environment). Two things ask for attention at once.** The "port 3000 is available" notification covers the
   composer while an approval waits. Suppress that toast while an approval is pending, or place it
   away from the panel.
6. **Fixed. Both "Always allow" rules say "session"** in a small grey line below the buttons. Say what is
   allowed in plain words ("Always allow browser checks in this session").
7. **Fixed (database files and `__pycache__` are out of the Explorer by default). The seeded workspace shows `tasks.db`** in the Explorer. The agent's SQLite file is data, not
   source; hide it by default or let the starter project add it to `.gitignore`.
8. **Fixed (a failed tool call no longer counts once a later call of the same tool goes through; the replay demo now ends with No Problems in the status bar). Status bar shows a warning count of 1 during the second approval** with no way to see what it
   is from the demo layout. Its cause was not looked into.

Not checked here: dark/light contrast with axe, keyboard order of the approval queue, a narrow
(1024 px) window, and the Source Control and Timeline views during this flow.
