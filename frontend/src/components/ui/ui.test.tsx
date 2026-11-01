import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeAll, describe, expect, it, vi } from "vitest";

import { Button, Input, Modal, Toast } from "@/components/ui";

beforeAll(() => {
  // jsdom has no layout, so offsetParent is always null and Modal's focus trap would see nothing focusable.
  Object.defineProperty(HTMLElement.prototype, "offsetParent", {
    configurable: true,
    get() {
      return this.parentNode;
    },
  });
});

describe("Button", () => {
  it("calls onClick when idle", async () => {
    const onClick = vi.fn();
    render(<Button onClick={onClick}>Save</Button>);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it("blocks clicks while loading, and reports it as busy without leaving the tab order", async () => {
    const onClick = vi.fn();
    render(<Button loading onClick={onClick}>Save</Button>);
    const button = screen.getByRole("button", { name: "Save" });
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).toBeEnabled();
    await userEvent.click(button);
    button.focus();
    await userEvent.keyboard("{Enter}");
    expect(onClick).not.toHaveBeenCalled();
  });

  it("a loading submit button does not submit its form", async () => {
    const onSubmit = vi.fn((e: React.FormEvent) => e.preventDefault());
    render(
      <form onSubmit={onSubmit}>
        <Button type="submit" loading>Go</Button>
      </form>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Go" }));
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("does not click when disabled", async () => {
    const onClick = vi.fn();
    render(<Button disabled onClick={onClick}>Save</Button>);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onClick).not.toHaveBeenCalled();
  });

  it("renders a link with href and blocks navigation while loading", async () => {
    const onClick = vi.fn();
    render(<Button href="/trips" loading onClick={onClick}>Go</Button>);
    const link = screen.getByRole("link", { name: "Go" });
    expect(link).toHaveAttribute("href", "/trips");
    expect(link).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(link);
    expect(onClick).not.toHaveBeenCalled();
  });
});

describe("Input", () => {
  it("is associated with its label", async () => {
    render(<Input label="Email address" />);
    const input = screen.getByLabelText("Email address");
    expect(input.tagName).toBe("INPUT");
    await userEvent.click(screen.getByText("Email address"));
    expect(input).toHaveFocus();
  });

  it("shows its error, marks the control invalid, and links the error to it", () => {
    render(<Input label="Email address" error="Enter a valid email address." />);
    const input = screen.getByLabelText("Email address");
    const error = screen.getByRole("alert");
    expect(error).toHaveTextContent("Enter a valid email address.");
    expect(input).toBeInvalid();
    expect(input).toHaveAccessibleDescription("Enter a valid email address.");
  });

  it("shows the hint as the description when there is no error, and the error replaces it", () => {
    const { rerender } = render(<Input label="Username" hint="3-20 characters" />);
    expect(screen.getByLabelText("Username")).toHaveAccessibleDescription("3-20 characters");
    expect(screen.getByLabelText("Username")).toBeValid();
    rerender(<Input label="Username" hint="3-20 characters" error="Taken" />);
    expect(screen.getByLabelText("Username")).toHaveAccessibleDescription("Taken");
    expect(screen.queryByText("3-20 characters")).not.toBeInTheDocument();
  });

  it("keeps a caller-supplied id and describedby", () => {
    render(<Input id="x" label="Name" error="Required" aria-describedby="extra" />);
    const input = screen.getByLabelText("Name");
    expect(input).toHaveAttribute("id", "x");
    expect(input.getAttribute("aria-describedby")).toBe("extra x-helper");
  });
});

function ModalHarness({ onClose = () => {}, busy = false, closeOnBackdrop }: { onClose?: () => void; busy?: boolean; closeOnBackdrop?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>Open</button>
      <button>Outside</button>
      <Modal
        open={open}
        onClose={() => {
          onClose();
          setOpen(false);
        }}
        title="Rename trip"
        busy={busy}
        closeOnBackdrop={closeOnBackdrop}
        footer={<Button>Save</Button>}
      >
        <Input label="Trip name" />
      </Modal>
    </>
  );
}

describe("Modal", () => {
  async function openModal() {
    const user = userEvent.setup();
    render(<ModalHarness />);
    await user.click(screen.getByRole("button", { name: "Open" }));
    return user;
  }

  it("renders an accessible dialog named by its title and moves focus into it", async () => {
    await openModal();
    const dialog = screen.getByRole("dialog", { name: "Rename trip" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(dialog).toContainElement(document.activeElement as HTMLElement);
  });

  it("closes on Escape and returns focus to the opener", async () => {
    const user = await openModal();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open" })).toHaveFocus();
  });

  it("closes on a backdrop click but not on a click inside the dialog", async () => {
    const user = await openModal();
    await user.click(screen.getByRole("dialog"));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.click(screen.getByRole("dialog").parentElement as HTMLElement);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("closes from the close button", async () => {
    const user = await openModal();
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("traps Tab and Shift+Tab inside the dialog", async () => {
    const user = await openModal();
    const dialog = screen.getByRole("dialog");
    // Focusables in order: Close, Trip name, Save.
    const close = screen.getByRole("button", { name: "Close" });
    const save = screen.getByRole("button", { name: "Save" });
    close.focus();

    await user.tab({ shift: true });
    expect(save).toHaveFocus();
    await user.tab();
    expect(close).toHaveFocus();

    for (let i = 0; i < 6; i++) {
      await user.tab();
      expect(dialog).toContainElement(document.activeElement as HTMLElement);
    }
    expect(screen.getByRole("button", { name: "Outside" })).not.toHaveFocus();
  });

  it("locks body scroll while open and restores it on close", async () => {
    const user = await openModal();
    expect(document.body.style.overflow).toBe("hidden");
    await user.keyboard("{Escape}");
    expect(document.body.style.overflow).toBe("");
  });

  it("ignores Escape, the backdrop and the close button while busy", async () => {
    const onClose = vi.fn();
    const user = userEvent.setup();
    render(<Modal open onClose={onClose} title="Saving" busy>body</Modal>);
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("dialog").parentElement as HTMLElement);
    expect(screen.getByRole("button", { name: "Close" })).toBeDisabled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("stays open on backdrop click when closeOnBackdrop is false, but still closes on Escape", async () => {
    const onClose = vi.fn();
    const user = userEvent.setup();
    render(<Modal open onClose={onClose} title="Sure?" closeOnBackdrop={false}>body</Modal>);
    await user.click(screen.getByRole("dialog").parentElement as HTMLElement);
    expect(onClose).not.toHaveBeenCalled();
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("Toast", () => {
  it("shows its message as a polite status, and nothing without one", () => {
    const { rerender } = render(<Toast message={null} />);
    expect(screen.queryByRole("status")).toBeNull();
    rerender(<Toast message="Saved" />);
    expect(screen.getByRole("status")).toHaveTextContent("Saved");
  });

  it("calls onClose after its duration", () => {
    vi.useFakeTimers();
    try {
      const onClose = vi.fn();
      render(<Toast message="Saved" onClose={onClose} duration={1000} />);
      vi.advanceTimersByTime(999);
      expect(onClose).not.toHaveBeenCalled();
      vi.advanceTimersByTime(1);
      expect(onClose).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });
});
