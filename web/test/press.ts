import { isValidElement, type ReactNode } from "react";

type Around = {
  tabIndex: number;
  focus: () => void;
  addEventListener: (name: string, leave: () => void) => void;
  removeAttribute: () => void;
};
type Pressed = { currentTarget: { parentElement: Around; closest: () => Around } };

/** Presses the first button with these words, without a browser. The components in between may not use hooks. `focus` is called
 * when the button hands the focus to what is around it. */
export function press(node: ReactNode, words: string, focus = () => {}): boolean {
  if (Array.isArray(node)) return node.some((one) => press(one, words, focus));
  if (!isValidElement<{ children?: ReactNode; onClick?: (event: Pressed) => void }>(node)) return false;
  if (typeof node.type === "function") {
    return press((node.type as (props: unknown) => ReactNode)(node.props), words, focus);
  }
  if (node.type === "button" && node.props.children === words) {
    // As in a browser, `focus` does nothing on a part of the page that has no `tabIndex`.
    let leave = () => {};
    const around: Around = {
      tabIndex: NaN,
      focus: () => around.tabIndex === -1 && focus(),
      addEventListener: (_, listener) => (leave = listener),
      removeAttribute: () => (around.tabIndex = NaN),
    };
    node.props.onClick?.({ currentTarget: { parentElement: around, closest: () => around } });
    // The focus goes on, and then the visitor clicks on the text.
    leave();
    around.focus();
    return true;
  }
  return press(node.props.children, words, focus);
}
