import { isValidElement, type ReactNode } from "react";

/** Presses the first button with these words, without a browser. The components in between may not use hooks. */
export function press(node: ReactNode, words: string): boolean {
  if (Array.isArray(node)) return node.some((one) => press(one, words));
  if (!isValidElement<{ children?: ReactNode; onClick?: () => void }>(node)) return false;
  if (typeof node.type === "function") {
    return press((node.type as (props: unknown) => ReactNode)(node.props), words);
  }
  if (node.type === "button" && node.props.children === words) {
    node.props.onClick?.();
    return true;
  }
  return press(node.props.children, words);
}
