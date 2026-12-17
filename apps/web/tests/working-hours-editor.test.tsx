import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { normalizeHours, WorkingHoursEditor } from "@/components/settings/working-hours-editor";

describe("WorkingHoursEditor", () => {
  it("shows closed days and open days", () => {
    render(<WorkingHoursEditor value={{ mon: [{ start: "09:00", end: "17:00" }] }} onChange={() => {}} />);
    expect(screen.getByLabelText("Monday open")).toBeChecked();
    expect(screen.getByLabelText("Tuesday open")).not.toBeChecked();
    expect(screen.getByLabelText("Monday opens")).toHaveValue("09:00");
  });

  it("opens a closed day with default hours", async () => {
    const onChange = vi.fn();
    render(<WorkingHoursEditor value={{}} onChange={onChange} />);
    await userEvent.click(screen.getByLabelText("Sunday open"));
    expect(onChange).toHaveBeenCalledWith({ sun: [{ start: "09:00", end: "18:00" }] });
  });

  it("closes a day and adds a split shift", async () => {
    const onChange = vi.fn();
    render(<WorkingHoursEditor value={{ mon: [{ start: "09:00", end: "13:00" }] }} onChange={onChange} />);
    await userEvent.click(screen.getByLabelText("Monday open"));
    expect(onChange).toHaveBeenLastCalledWith({ mon: [] });
    await userEvent.click(screen.getByRole("button", { name: "+ Add hours" }));
    expect(onChange).toHaveBeenLastCalledWith({
      mon: [
        { start: "09:00", end: "13:00" },
        { start: "14:00", end: "18:00" },
      ],
    });
  });

  it("disables everything when read-only", () => {
    render(
      <WorkingHoursEditor value={{ mon: [{ start: "09:00", end: "17:00" }] }} onChange={() => {}} disabled />,
    );
    expect(screen.getByLabelText("Monday open")).toBeDisabled();
    expect(screen.getByLabelText("Monday opens")).toBeDisabled();
  });

  it("drops closed days before sending to the API", () => {
    expect(normalizeHours({ mon: [{ start: "09:00", end: "17:00" }], tue: [] })).toEqual({
      mon: [{ start: "09:00", end: "17:00" }],
    });
  });
});
