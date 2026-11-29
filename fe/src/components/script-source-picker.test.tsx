import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ScriptSourcePicker } from "./script-source-picker";

function renderPicker(canKeepWording = true) {
  const onGenerate = vi.fn();
  render(
    <ScriptSourcePicker
      canKeepWording={canKeepWording}
      isStarting={false}
      onGenerate={onGenerate}
    />,
  );
  return onGenerate;
}

describe("ScriptSourcePicker", () => {
  it("writes from the topic without a source", () => {
    const onGenerate = renderPicker();

    fireEvent.click(screen.getByRole("button", { name: "Generate script" }));

    expect(onGenerate).toHaveBeenCalledWith();
  });

  it("keeps my own script word for word", () => {
    const onGenerate = renderPicker();

    fireEvent.click(screen.getByRole("radio", { name: "My own script" }));
    fireEvent.change(screen.getByLabelText("Your script"), {
      target: { value: "  One.\n\nTwo.\n\nThree. " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Split into scenes" }));

    expect(onGenerate).toHaveBeenCalledWith({
      source_text: "One.\n\nTwo.\n\nThree.",
      keep_wording: true,
    });
  });

  it("bases the script on a web page, and checks the address", () => {
    const onGenerate = renderPicker(false);

    expect(screen.queryByRole("radio", { name: "My own script" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "A text or web page" }));
    const address = screen.getByLabelText("Or a web page");
    fireEvent.change(address, { target: { value: "shop.example/shoes" } });
    expect(screen.getByRole("button", { name: "Write the script" })).toBeDisabled();
    fireEvent.change(address, { target: { value: "https://shop.example/shoes" } });
    expect(screen.getByLabelText("Text to base it on")).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Write the script" }));

    expect(onGenerate).toHaveBeenCalledWith({
      source_url: "https://shop.example/shoes",
      keep_wording: false,
    });
  });
});
