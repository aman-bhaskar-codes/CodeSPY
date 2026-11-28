import { useState, type KeyboardEvent } from "react";
import { Button } from "../ui/Button";
import { InlineNotice } from "../ui/InlineNotice";
import { Modal } from "../ui/Modal";
import {
  COMMAND_LABELS,
  DEFAULT_BINDINGS,
  KeybindingRegistry,
  chordFromEvent,
  displayKey,
} from "./keybindings";
import styles from "./KeyboardShortcuts.module.css";

type Overrides = Record<string, readonly string[]>;

interface Props {
  open: boolean;
  overrides: Overrides;
  onChange: (next: Overrides) => void;
  onClose: () => void;
}

/** The workbench's keyboard shortcuts: each can be changed to another chord, or put back. Kept in this browser only. */
export function KeyboardShortcuts({
  open,
  overrides,
  onChange,
  onClose,
}: Props) {
  const [recording, setRecording] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const registry = new KeybindingRegistry(DEFAULT_BINDINGS, overrides);

  function record(id: string, event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key === "Escape" || event.key === "Tab") return;
    event.preventDefault();
    event.stopPropagation();
    const chord = chordFromEvent(event.nativeEvent);
    if (!chord) {
      if (!["Control", "Meta", "Alt", "Shift"].includes(event.key))
        setProblem("Use Ctrl or Cmd with a key, or a function key.");
      return;
    }
    const candidate = { ...overrides, [id]: [chord] };
    const clash = new KeybindingRegistry(DEFAULT_BINDINGS, candidate)
      .conflicts()
      .find((c) => c.ids.includes(id));
    if (clash) {
      const other = clash.ids.find((x) => x !== id) ?? id;
      setProblem(
        `${displayKey(chord)} is already used by ${COMMAND_LABELS[other] ?? other}.`,
      );
      return;
    }
    setProblem(null);
    setRecording(null);
    onChange(candidate);
  }

  return (
    <Modal
      open={open}
      title="Keyboard shortcuts"
      description="Choose a command's shortcut, then press the keys you want. Changes stay in this browser."
      onClose={() => {
        setRecording(null);
        setProblem(null);
        onClose();
      }}
    >
      {problem && <InlineNotice tone="danger">{problem}</InlineNotice>}
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col">Command</th>
            <th scope="col">Shortcut</th>
            <th scope="col">
              <span className={styles.hidden}>Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {DEFAULT_BINDINGS.map((binding) => {
            const label = COMMAND_LABELS[binding.id] ?? binding.id;
            const changed = binding.id in overrides;
            const isRecording = recording === binding.id;
            return (
              <tr key={binding.id}>
                <th scope="row">{label}</th>
                <td>
                  {registry.keysFor(binding.id).map((key) => (
                    <kbd key={key}>{displayKey(key)}</kbd>
                  ))}
                  {changed && <span className="muted"> (changed)</span>}
                </td>
                <td className={styles.actions}>
                  <Button
                    aria-label={
                      isRecording
                        ? `Press the new keys for ${label}`
                        : `Change shortcut for ${label}`
                    }
                    onClick={() => {
                      setProblem(null);
                      setRecording(isRecording ? null : binding.id);
                    }}
                    onKeyDown={
                      isRecording
                        ? (event) => record(binding.id, event)
                        : undefined
                    }
                  >
                    {isRecording ? "Press keys…" : "Change"}
                  </Button>
                  {changed && (
                    <Button
                      aria-label={`Reset shortcut for ${label}`}
                      onClick={() => {
                        const { [binding.id]: _gone, ...rest } = overrides;
                        void _gone;
                        setProblem(null);
                        onChange(rest);
                      }}
                    >
                      Reset
                    </Button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p>
        <Button
          disabled={Object.keys(overrides).length === 0}
          onClick={() => {
            setProblem(null);
            setRecording(null);
            onChange({});
          }}
        >
          Reset all shortcuts
        </Button>
      </p>
    </Modal>
  );
}
