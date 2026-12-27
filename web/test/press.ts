import { isValidElement, type ReactNode } from "react";

type Pressed = { currentTarget: { parentElement: { focus: () => void } } };

/** Presses the first button with these words, without a browser. The components in between may not use hooks. `focus` is called
 * when the button hands the focus to what is around it. */
export function press(node: ReactNode, words: string, focus = () => {}): boolean {
  if (Array.isArray(node)) return node.some((one) => press(one, words, focus));
  if (!isValidElement<{ children?: ReactNode; onClick?: (event: Pressed) => void }>(node)) return false;
  if (typeof node.type === "function") {
    return press((node.type as (props: unknown) => ReactNode)(node.props), words, focus);
  }
  if (node.type === "button" && node.props.children === words) {
    node.props.onClick?.({ currentTarget: { parentElement: { focus } } });
    return true;
  }
  return press(node.props.children, words, focus);
}
