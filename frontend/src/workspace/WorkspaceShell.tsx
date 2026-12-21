import type React from "react";
import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  Braces,
  CircleAlert,
  FileCode2,
  FileText,
  Binary,
  Files,
  GitBranch,
  LayoutDashboard,
  ListChecks,
  Search,
  Upload,
  Workflow,
} from "lucide-react";
import { ThemeProvider, ThemeToggle, useTheme } from "../theme/ThemeProvider";
import { StatusBadge } from "../ui/StatusBadge";
import { Button } from "../ui/Button";
import styles from "./WorkspaceShell.module.css";
import { BottomPanel } from "./BottomPanel";
import { CommandPalette } from "./CommandPalette";
import type { Command } from "./commands";
import { EditorTabs } from "./EditorTabs";
import { Splitter } from "./Splitter";
import {
  SIDEBAR_MAX,
  SIDEBAR_MIN,
  SIDEBAR_STEP,
  useWorkbenchLayout,
} from "./useWorkbenchLayout";
import { KeyboardShortcuts } from "./KeyboardShortcuts";
import {
  DEFAULT_BINDINGS,
  KeybindingRegistry,
  loadOverrides,
  saveOverrides,
} from "./keybindings";
import { useWorkbenchKeys } from "./useWorkbenchKeys";
import { useWorkbenchObserver } from "./useWorkbenchObserver";

export interface WorkspaceDestination {
  id: string;
  label: string;
  enabled: boolean;
}
interface Props {
  children: ReactNode;
  sessionState: "checking" | "available" | "unavailable";
  destinations: readonly WorkspaceDestination[];
  repositoryLabel?: string;
  snapshotId?: string | null;
  /** Extra palette commands supplied by the screens. */
  commands?: readonly Command[];
  /** Content for the explorer side bar, below the repository and snapshot. */
  explorer?: ReactNode;
  /** The file pickers (Go to file, Go to symbol), supplied by the screen that knows the snapshot. */
  renderPicker?: (kind: "file" | "symbol", onClose: () => void) => ReactNode;
  /** A source file is open: enables Go to symbol. */
  fileOpen?: boolean;
  /** The Find in files view, shown as a bottom panel tab (Ctrl+Shift+F). */
  search?: ReactNode;
  /** Split the editor, or close the split (Ctrl+Backslash). */
  onSplitEditor?: () => void;
  onSignOut?: () => void;
  signingOut?: boolean;
  /** The agent: its panel (right side bar), its command log (bottom panel tab) and a status bar label. */
  agent?: {
    panel: ReactNode;
    problems?: ReactNode;
    evidence?: ReactNode;
    terminal?: ReactNode;
    log: ReactNode;
    statusLabel: ReactNode;
  };
}
const icons = {
  "workspace-home": LayoutDashboard,
  "upload-title": Upload,
  "inventory-title": Files,
  "structural-title": GitBranch,
  "binary-title": Binary,
  "findings-title": ListChecks,
  "retrieval-title": Search,
  "workbench-title": Workflow,
  "source-title": FileText,
};
const WorkspaceView = createContext("workspace-home");

/** The id of the view the person has open (a pane id, or "workspace-home"). */
export function useActiveView(): string {
  return useContext(WorkspaceView);
}

export function WorkspacePane({
  id,
  children,
  overview = false,
}: {
  id: string;
  children: ReactNode;
  overview?: boolean;
}) {
  const active = useContext(WorkspaceView);
  const isKnownView = active in icons;
  return (
    <div
      hidden={
        isKnownView &&
        active !== id &&
        !(active === "workspace-home" && overview)
      }
    >
      {children}
    </div>
  );
}

export function WorkspaceHeading() {
  const active = useContext(WorkspaceView);
  const headings: Record<string, [string, string]> = {
    "workspace-home": [
      "Workspace overview",
      "Add a codebase, inspect its source and follow the evidence through analysis and investigation.",
    ],
    "upload-title": [
      "Add a codebase",
      "Upload an archive or import from an authorized GitHub repository.",
    ],
    "inventory-title": [
      "Source files",
      "Inspect admitted paths, content identities and analysis eligibility.",
    ],
    "structural-title": [
      "Architecture",
      "Explore syntax, symbols and supported structural relationships.",
    ],
    "findings-title": [
      "Findings",
      "Review scanner observations, source support and human decisions.",
    ],
    "retrieval-title": [
      "Search & memory",
      "Build source indexes, inspect context and review repository knowledge.",
    ],
    "source-title": [
      "Source",
      "Read one file as the analysis sees it, read-only and redacted.",
    ],
    "workbench-title": [
      "Investigations",
      "Ask a bounded question, inspect evidence and recover saved work.",
    ],
  };
  const [title, description] = headings[active] ?? headings["workspace-home"];
  return (
    <div className="intro">
      <p className="eyebrow">Codebase workspace</p>
      <h1 id="workspace-home" tabIndex={-1}>
        {title}
      </h1>
      <p>{description}</p>
    </div>
  );
}

export function WorkspaceShell(props: Props) {
  return (
    <ThemeProvider>
      <ShellContent {...props} />
    </ThemeProvider>
  );
}

function ShellContent({
  children,
  sessionState,
  destinations,
  repositoryLabel,
  snapshotId,
  explorer,
  commands = [],
  renderPicker,
  fileOpen = false,
  search,
  onSplitEditor,
  onSignOut,
  signingOut,
  agent,
}: Props) {
  const [active, setActive] = useState(() =>
    window.location.hash.slice(1) in icons
      ? window.location.hash.slice(1)
      : "workspace-home",
  );
  useEffect(() => {
    const update = () => {
      const id = window.location.hash.slice(1) || "workspace-home";
      if (!(id in icons)) return;
      setActive(id);
      if (id in icons)
        requestAnimationFrame(() => document.getElementById(id)?.focus());
    };
    window.addEventListener("hashchange", update);
    window.addEventListener("popstate", update);
    return () => {
      window.removeEventListener("hashchange", update);
      window.removeEventListener("popstate", update);
    };
  }, []);
  const sessionLabel = {
    checking: "Checking session",
    available: "Session active",
    unavailable: "Sign-in required",
  }[sessionState];
  const rootRef = useRef<HTMLDivElement>(null);
  const layout = useWorkbenchLayout();
  const mainRef = useRef<HTMLElement>(null);
  const { problems, output } = useWorkbenchObserver(mainRef);
  const theme = useTheme();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [picker, setPicker] = useState<"file" | "symbol" | null>(null);
  const [overrides, setOverrides] =
    useState<Record<string, readonly string[]>>(loadOverrides);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const registry = useMemo(
    () => new KeybindingRegistry(DEFAULT_BINDINGS, overrides),
    [overrides],
  );
  const keyLabel = (id: string) => registry.display(id);
  useWorkbenchKeys(
    rootRef,
    registry,
    {
      "view.toggleSidebar": layout.toggleSidebar,
      "view.togglePanel": layout.togglePanel,
      "view.toggleAgent": agent ? layout.toggleAgent : undefined,
      "workbench.commandPalette": () => setPaletteOpen(true),
      "settings.keyboard": () => setSettingsOpen(true),
      "file.quickOpen": renderPicker ? () => setPicker("file") : undefined,
      "search.find": search ? showSearch : undefined,
      "view.terminal": agent?.terminal ? showTerminal : undefined,
      "editor.split": fileOpen ? onSplitEditor : undefined,
      "symbol.goto": renderPicker ? () => setPicker("symbol") : undefined,
    },
    {
      sidebarVisible: layout.sidebarVisible,
      panelVisible: layout.panelVisible,
      agentAvailable: !!agent,
      agentVisible: layout.agentVisible,
      fileOpen,
    },
  );
  function showTerminal() {
    layout.showPanel("terminal");
    requestAnimationFrame(() =>
      document
        .querySelector<HTMLElement>("#panel-body .xterm-helper-textarea")
        ?.focus(),
    );
  }
  function showSearch() {
    layout.showPanel("search");
    requestAnimationFrame(() =>
      document.getElementById("search-query")?.focus(),
    );
  }
  const paletteCommands: Command[] = [
    ...destinations
      .filter((d) => d.enabled)
      .map((d) => ({
        id: `go-${d.id}`,
        title: `Go to ${d.label}`,
        keywords: "open view navigate",
        run: () => window.location.assign(`#${d.id}`),
      })),
    {
      id: "toggle-sidebar",
      title: "View: Toggle explorer",
      shortcut: keyLabel("view.toggleSidebar"),
      run: layout.toggleSidebar,
    },
    {
      id: "toggle-panel",
      title: "View: Toggle panel",
      shortcut: keyLabel("view.togglePanel"),
      run: layout.togglePanel,
    },
    {
      id: "show-problems",
      title: "View: Show problems",
      run: () => layout.showPanel("problems"),
    },
    {
      id: "show-output",
      title: "View: Show output",
      run: () => layout.showPanel("output"),
    },
    ...(agent
      ? [
          {
            id: "toggle-agent",
            title: "View: Toggle agent panel",
            shortcut: keyLabel("view.toggleAgent"),
            run: layout.toggleAgent,
          },
          {
            id: "show-evidence",
            title: "View: Show agent evidence",
            run: () => layout.showPanel("evidence"),
          },
          {
            id: "show-agent-log",
            title: "View: Show agent log",
            run: () => layout.showPanel("agent-log"),
          },
        ]
      : []),
    ...(renderPicker
      ? [
          {
            id: "quick-open",
            title: "Go to file…",
            keywords: "open quick file",
            shortcut: keyLabel("file.quickOpen"),
            run: () => setPicker("file"),
          },
          ...(fileOpen
            ? [
                {
                  id: "goto-symbol",
                  title: "Go to symbol in file…",
                  keywords: "outline function class",
                  shortcut: keyLabel("symbol.goto"),
                  run: () => setPicker("symbol"),
                },
              ]
            : []),
        ]
      : []),
    ...(fileOpen && onSplitEditor
      ? [
          {
            id: "split-editor",
            title: "View: Split editor",
            keywords: "side by side group",
            shortcut: keyLabel("editor.split"),
            run: onSplitEditor,
          },
        ]
      : []),
    ...(agent?.terminal
      ? [
          {
            id: "show-terminal",
            title: "View: Show terminal",
            keywords: "shell console",
            shortcut: keyLabel("view.terminal"),
            run: showTerminal,
          },
        ]
      : []),
    ...(search
      ? [
          {
            id: "find-in-files",
            title: "Search: Find in files",
            keywords: "grep text lexical",
            shortcut: keyLabel("search.find"),
            run: showSearch,
          },
        ]
      : []),
    {
      id: "keyboard-shortcuts",
      title: "Preferences: Keyboard shortcuts",
      keywords: "keybindings keys rebind",
      shortcut: keyLabel("settings.keyboard"),
      run: () => setSettingsOpen(true),
    },
    {
      id: "toggle-theme",
      title: `Preferences: Switch to ${theme.theme === "dark" ? "light" : "dark"} theme`,
      keywords: "color appearance",
      run: theme.toggle,
    },
    ...commands,
  ];
  const activeLabel = destinations.find((d) => d.id === active)?.label;
  return (
    <WorkspaceView.Provider value={active}>
      <div
        ref={rootRef}
        className={styles.shell}
        data-workbench=""
        data-sidebar={layout.sidebarVisible ? "open" : "closed"}
        data-agent={agent ? (layout.agentVisible ? "open" : "closed") : "none"}
        style={
          {
            "--workbench-sidebar": `${layout.sidebarWidth}px`,
            "--workbench-agent-width":
              agent && layout.agentVisible ? "380px" : "0px",
          } as React.CSSProperties
        }
      >
        <a className={styles.skip} href="#workspace-content">
          Skip to workspace
        </a>
        <header className={styles.header}>
          <a
            href="#workspace-home"
            className={styles.brand}
            aria-label="CodeSPY home"
          >
            <span className={styles.mark}>
              <Braces size={16} aria-hidden="true" />
            </span>
            <span>CodeSPY</span>
          </a>
          <span className={styles.productLabel}>
            {repositoryLabel ? `${repositoryLabel} · ` : ""}
            Source workspace
          </span>
          <div className={styles.controls}>
            <StatusBadge
              tone={sessionState === "available" ? "success" : "neutral"}
            >
              {sessionLabel}
            </StatusBadge>
            <ThemeToggle />
            {onSignOut && (
              <Button pending={signingOut} onClick={onSignOut}>
                Sign out
              </Button>
            )}
          </div>
        </header>
        <nav
          className={styles.activityBar}
          aria-label="Workspace sections"
          data-part="activity"
        >
          {destinations.map((item) => {
            const Icon = icons[item.id as keyof typeof icons] ?? FileCode2;
            const content = (
              <>
                <Icon size={22} aria-hidden="true" />
                <span className={styles.label}>{item.label}</span>
              </>
            );
            return item.enabled ? (
              <a
                key={item.id}
                href={`#${item.id}`}
                title={item.label}
                aria-current={active === item.id ? "location" : undefined}
              >
                {content}
              </a>
            ) : (
              <span
                key={item.id}
                className={styles.unavailable}
                title={item.label}
                aria-disabled="true"
                aria-describedby="workspace-access-hint"
              >
                {content}
              </span>
            );
          })}
        </nav>
        <aside
          className={styles.sidebar}
          aria-label="Explorer"
          data-part="sidebar"
          tabIndex={-1}
        >
          <p className={styles.caption}>Explorer</p>
          <div className={styles.context}>
            <strong className={styles.repository}>
              {repositoryLabel || "No repository selected"}
            </strong>
            <span className={styles.snapshot}>
              {snapshotId
                ? `Snapshot ${snapshotId.slice(0, 8)}`
                : "No snapshot selected"}
            </span>
          </div>
          {explorer}
          {destinations.some((item) => !item.enabled) && (
            <p id="workspace-access-hint" className={styles.hint}>
              {sessionState === "available"
                ? "Add a codebase to open the analysis views."
                : "Sign in to add a codebase and open its analysis views."}
            </p>
          )}
          <div className={styles.sidebarFoot}>
            <FileCode2 size={14} aria-hidden="true" /> Evidence starts with
            source.
          </div>
          <Splitter
            label="Resize explorer"
            value={layout.sidebarWidth}
            min={SIDEBAR_MIN}
            max={SIDEBAR_MAX}
            step={SIDEBAR_STEP}
            onChange={layout.setSidebarWidth}
            onReset={layout.resetSidebarWidth}
          />
        </aside>
        <div className={styles.editorArea}>
          <EditorTabs
            active={active}
            labels={{
              ...Object.fromEntries(destinations.map((d) => [d.id, d.label])),
              "source-title": "Source",
            }}
          />
          <main
            ref={mainRef}
            id="workspace-content"
            tabIndex={-1}
            className={styles.main}
            data-part="editor"
          >
            {children}
          </main>
          {(layout.panelVisible || agent?.terminal) && (
            <BottomPanel
              hidden={!layout.panelVisible}
              height={layout.panelHeight}
              tab={
                ((layout.panelTab === "agent-log" ||
                  layout.panelTab === "evidence" ||
                  layout.panelTab === "terminal") &&
                  !agent) ||
                (layout.panelTab === "search" && !search)
                  ? "problems"
                  : layout.panelTab
              }
              problemsExtra={agent?.problems}
              extraTabs={[
                ...(search
                  ? [
                      {
                        id: "search" as const,
                        label: "Search",
                        content: search,
                      },
                    ]
                  : []),
                ...(agent?.terminal
                  ? [
                      {
                        id: "terminal" as const,
                        label: "Terminal",
                        content: agent.terminal,
                        keepMounted: true,
                      },
                    ]
                  : []),
                ...(agent?.evidence
                  ? [
                      {
                        id: "evidence" as const,
                        label: "Evidence",
                        content: agent.evidence,
                      },
                    ]
                  : []),
                ...(agent
                  ? [
                      {
                        id: "agent-log" as const,
                        label: "Agent log",
                        content: agent.log,
                      },
                    ]
                  : []),
              ]}
              problems={problems}
              output={output}
              onTab={layout.showPanel}
              onHeight={layout.setPanelHeight}
              onResetHeight={layout.resetPanelHeight}
              onClose={layout.togglePanel}
            />
          )}
        </div>
        {agent && layout.agentVisible && (
          <aside
            className={styles.agent}
            aria-label="Agent"
            data-part="agent"
            tabIndex={-1}
          >
            {agent.panel}
          </aside>
        )}
        <footer className={styles.footer} data-part="status" tabIndex={-1}>
          <span className={styles.statusItems}>
            <span>{sessionLabel}</span>
            {repositoryLabel && <span>{repositoryLabel}</span>}
            {snapshotId && <span>Snapshot {snapshotId.slice(0, 8)}</span>}
            {activeLabel && <span>{activeLabel}</span>}
          </span>
          <span className={styles.statusActions}>
            {agent && (
              <button
                type="button"
                onClick={
                  layout.agentVisible ? layout.toggleAgent : layout.showAgent
                }
                aria-expanded={layout.agentVisible}
                title={`Toggle agent panel (${keyLabel("view.toggleAgent")})`}
              >
                Agent: {agent.statusLabel}
              </button>
            )}
            <button
              type="button"
              onClick={() => layout.showPanel("problems")}
              aria-label={`Problems: ${problems.length}`}
              title="Show problems"
            >
              <CircleAlert size={12} aria-hidden="true" /> {problems.length}
            </button>
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              title={`Command palette (${keyLabel("workbench.commandPalette")})`}
            >
              Commands
            </button>
            <button
              type="button"
              onClick={layout.togglePanel}
              aria-expanded={layout.panelVisible}
              title={`Toggle panel (${keyLabel("view.togglePanel")})`}
            >
              Panel
            </button>
            <span>
              <span className={styles.evidenceDot} aria-hidden="true" /> Source
              files are read-only
            </span>
          </span>
        </footer>
        {picker &&
          renderPicker?.(picker, () => {
            setPicker(null);
            requestAnimationFrame(() =>
              document.getElementById("workspace-content")?.focus(),
            );
          })}
        <KeyboardShortcuts
          open={settingsOpen}
          overrides={overrides}
          onChange={(next) => {
            setOverrides(next);
            saveOverrides(next);
          }}
          onClose={() => setSettingsOpen(false)}
        />
        <CommandPalette
          open={paletteOpen}
          commands={paletteCommands}
          onClose={() => setPaletteOpen(false)}
        />
      </div>
    </WorkspaceView.Provider>
  );
}
