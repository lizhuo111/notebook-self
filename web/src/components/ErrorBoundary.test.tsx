import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ErrorBoundary } from "./ErrorBoundary";

function BrokenComponent({ shouldThrow }: { shouldThrow: boolean }) {
  if (shouldThrow) throw new Error("组件状态异常");
  return <div>工作区恢复正常</div>;
}

describe("ErrorBoundary", () => {
  it("renders an accessible recovery screen instead of crashing the whole app", async () => {
    const user = userEvent.setup();
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      const { rerender } = render(
        <ErrorBoundary>
          <BrokenComponent shouldThrow={true} />
        </ErrorBoundary>,
      );

      expect(screen.getByRole("alert")).toHaveTextContent("研究台视图暂时中断");
      expect(screen.getByText("组件状态异常")).toBeInTheDocument();

      rerender(
        <ErrorBoundary>
          <BrokenComponent shouldThrow={false} />
        </ErrorBoundary>,
      );
      await user.click(screen.getByRole("button", { name: "尝试恢复视图" }));
      expect(screen.getByText("工作区恢复正常")).toBeInTheDocument();
    } finally {
      consoleError.mockRestore();
    }
  });
});
