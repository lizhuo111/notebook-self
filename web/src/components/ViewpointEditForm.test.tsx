import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "../api/client";
import { viewpoint } from "../test/fixtures";
import { ViewpointEditForm } from "./ViewpointEditForm";

vi.mock("../api/client", () => ({ apiClient: { updateViewpoint: vi.fn() } }));

describe("ViewpointEditForm", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.updateViewpoint).mockResolvedValue({
      ...viewpoint,
      statement: "修订后的观点",
      edited_by_user: true,
    });
  });

  it("submits every editable field and canonical evidence once without creating version history", async () => {
    const user = userEvent.setup();
    const onSaved = vi.fn();
    render(<ViewpointEditForm viewpoint={viewpoint} onSaved={onSaved} onCancel={vi.fn()} />);

    await user.clear(screen.getByLabelText("观点陈述"));
    await user.type(screen.getByLabelText("观点陈述"), "修订后的观点");
    await user.clear(screen.getByLabelText("证据引文 1"));
    await user.type(screen.getByLabelText("证据引文 1"), "真正要看");
    await user.click(screen.getByRole("button", { name: "保存当前版本" }));

    const expected = {
      type: viewpoint.type,
      topic_label: viewpoint.topic_label,
      statement: "修订后的观点",
      rationale: viewpoint.rationale,
      subject: viewpoint.subject,
      direction: viewpoint.direction,
      time_range_start: viewpoint.time_range_start,
      time_range_end: viewpoint.time_range_end,
      conditions: viewpoint.conditions,
      uncertainty: viewpoint.uncertainty,
      evidence: [{ evidence_id: "segment:0", quote: "真正要看" }],
    };
    await waitFor(() => expect(apiClient.updateViewpoint).toHaveBeenCalledExactlyOnceWith(viewpoint.id, expected));
    expect(onSaved).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("版本历史")).not.toBeInTheDocument();
  });

  it("selects another real source segment and uses its verifiable quote", async () => {
    const user = userEvent.setup();
    const availableEvidence: typeof viewpoint.evidence = [
      viewpoint.evidence[0],
      { ...viewpoint.evidence[0], id: "source-segment-2", evidence_key: "segment:1", transcript_segment_id: "segment-2", quote: "另一个资金观察段落" },
    ];
    render(<ViewpointEditForm viewpoint={viewpoint} availableEvidence={availableEvidence} onSaved={vi.fn()} onCancel={vi.fn()} />);
    await user.selectOptions(screen.getByLabelText("证据位置 1"), "segment:1");
    expect(screen.getByLabelText("证据引文 1")).toHaveValue("另一个资金观察段落");
    await user.click(screen.getByRole("button", { name: "保存当前版本" }));
    await waitFor(() => expect(apiClient.updateViewpoint).toHaveBeenCalledWith(viewpoint.id, expect.objectContaining({
      evidence: [{ evidence_id: "segment:1", quote: "另一个资金观察段落" }],
    })));
  });

  it("cancels without changing the saved viewpoint", async () => {
    const user = userEvent.setup();
    const onCancel = vi.fn();
    const form = (open: boolean) => open
      ? <ViewpointEditForm viewpoint={viewpoint} onSaved={vi.fn()} onCancel={onCancel} />
      : <p>编辑已关闭</p>;
    const { rerender } = render(form(true));
    await user.clear(screen.getByLabelText("观点陈述"));
    await user.type(screen.getByLabelText("观点陈述"), "未保存的修改");
    await user.click(screen.getByRole("button", { name: "取消编辑" }));
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(apiClient.updateViewpoint).not.toHaveBeenCalled();

    rerender(form(false));
    rerender(form(true));
    expect(screen.getByLabelText("观点陈述")).toHaveValue(viewpoint.statement);
    expect(screen.queryByDisplayValue("未保存的修改")).not.toBeInTheDocument();
    expect(viewpoint.statement).toBe("资金环境改善仍需满足持续性条件");
    expect(viewpoint.evidence[0].quote).toBe("真正要看的是后续能否连续");
  });
});
