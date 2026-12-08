import { useEffect, useRef } from "react";
import { basicSetup } from "codemirror";
import { EditorView, keymap } from "@codemirror/view";
import { Compartment, EditorState } from "@codemirror/state";
import { indentWithTab } from "@codemirror/commands";
import { indentUnit } from "@codemirror/language";
import { python } from "@codemirror/lang-python";
import { oneDark } from "@codemirror/theme-one-dark";
import { currentTheme } from "../theme";

const themeFor = () => (currentTheme() === "dark" ? oneDark : []);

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
    const themeSlot = new Compartment();
    const view = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: initial,
        extensions: [
          basicSetup,
          python(),
          themeSlot.of(themeFor()),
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
    // Follow the page's light/dark switch (syntax colours included).
    const watcher = new MutationObserver(() => view.dispatch({ effects: themeSlot.reconfigure(themeFor()) }));
    watcher.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => {
      watcher.disconnect();
      view.destroy();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return <div className="code-editor" ref={host} />;
}
