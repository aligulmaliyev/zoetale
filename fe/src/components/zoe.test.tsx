import { render, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { workPose, Zoe } from "./zoe";

function zoes(container: HTMLElement): HTMLElement[] {
  return [...container.querySelectorAll<HTMLElement>("[data-zoe]")];
}

describe("Zoe", () => {
  it("is decorative", async () => {
    const { container } = render(<Zoe pose="idle" />);
    await waitFor(() => expect(container.querySelector("svg")).not.toBeNull());
    expect(zoes(container)[0]).toHaveAttribute("aria-hidden", "true");
  });

  it("gives two instances different ids, classes, and keyframes", async () => {
    const { container } = render(
      <>
        <Zoe pose="hello" />
        <Zoe pose="hello" />
      </>,
    );
    await waitFor(() => expect(container.querySelectorAll("svg").length).toBeGreaterThan(0));
    const [first, second] = zoes(container).map((zoe) => zoe.innerHTML);
    expect(first).not.toContain("__Z__");
    expect(first).not.toEqual(second);
  });

  it("inlines both theme files on the theme's ground, and one file on a fixed ground", async () => {
    const { container } = render(
      <>
        <Zoe pose="happy" />
        <Zoe pose="happy" ground="dark" />
      </>,
    );
    await waitFor(() => expect(container.querySelectorAll("svg").length).toBe(3));
    const [themed, fixed] = zoes(container);
    expect(themed.querySelector(".zoe-on-dark svg")).not.toBeNull();
    expect(themed.querySelector(".zoe-on-light svg")).not.toBeNull();
    expect(fixed.querySelectorAll("svg")).toHaveLength(1);
  });

  it("thinks while work is queued and works while it runs", () => {
    expect(workPose("queued")).toBe("think");
    expect(workPose(null)).toBe("think");
    expect(workPose("running")).toBe("working");
  });
});
