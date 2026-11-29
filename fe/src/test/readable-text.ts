/** What a screen reader reads in an element: its text without `aria-hidden` parts (an amount
 * of credits is drawn as icon + number, and read as "120 credits"). */
export function readableText(element: Element): string {
  const copy = element.cloneNode(true) as Element;
  copy.querySelectorAll('[aria-hidden="true"]').forEach((node) => node.remove());
  return (copy.textContent ?? "").replace(/\s+/g, " ").trim();
}

/** A matcher for `getByText`: the innermost element whose readable text is `expected`. */
export function readable(expected: string | RegExp) {
  return (_content: string, element: Element | null): boolean => {
    if (!element) {
      return false;
    }
    const matches = (node: Element) => {
      const text = readableText(node);
      return typeof expected === "string" ? text === expected : expected.test(text);
    };
    return matches(element) && !Array.from(element.children).some(matches);
  };
}
