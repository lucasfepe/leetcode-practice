import { useEffect, useRef } from "react";
import { basicSetup } from "codemirror";
import { EditorView, keymap } from "@codemirror/view";
import { EditorState } from "@codemirror/state";
import { indentWithTab } from "@codemirror/commands";
import { indentUnit } from "@codemirror/language";
import { python } from "@codemirror/lang-python";

interface Props {
  initial: string;
  onChange: (text: string) => void;
  onSaveShortcut?: () => void;
}

/** A Python editor. It owns its text after mount: remount it (with a React key) to load another file. */
export default function CodeEditor({ initial, onChange, onSaveShortcut }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const changeRef = useRef(onChange);
  const saveRef = useRef(onSaveShortcut);
  changeRef.current = onChange;
  saveRef.current = onSaveShortcut;

  useEffect(() => {
    if (!host.current) return;
    const view = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: initial,
        extensions: [
          basicSetup,
          python(),
          indentUnit.of("    "),
          EditorState.tabSize.of(4),
          keymap.of([
            indentWithTab,
            {
              key: "Mod-s",
              preventDefault: true,
              run: () => {
                saveRef.current?.();
                return true;
              },
            },
          ]),
          EditorView.updateListener.of((u) => {
            if (u.docChanged) changeRef.current(u.state.doc.toString());
          }),
        ],
      }),
    });
    return () => view.destroy();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return <div className="code-editor" ref={host} />;
}
