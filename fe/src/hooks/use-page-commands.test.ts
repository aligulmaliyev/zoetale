import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { pageCommands, usePageCommands, type PageCommand } from "@/hooks/use-page-commands";

function command(id: string, run: () => void = () => {}): PageCommand {
  return { id, group: "actions", label: id, icon: "check", run };
}

describe("usePageCommands", () => {
  it("lists each page's commands once, runs the latest handler, and forgets unmounted pages", () => {
    const first = vi.fn();
    const second = vi.fn();
    const shell = renderHook(({ items }) => usePageCommands(items), {
      initialProps: { items: [command("approve", first), command("render")] },
    });
    // The same action offered by a second component is listed once.
    const button = renderHook(() => usePageCommands([command("approve")]));
    expect(pageCommands().map((item) => item.id)).toEqual(["approve", "render"]);

    shell.rerender({ items: [command("approve", second), command("render")] });
    pageCommands()[0].run();
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledOnce();

    shell.unmount();
    button.unmount();
    expect(pageCommands()).toEqual([]);
  });
});
