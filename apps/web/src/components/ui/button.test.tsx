/// <reference types="@testing-library/jest-dom" />
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { Button } from "@/components/ui/button";

describe("Button", () => {
  it("renders children", () => {
    render(<Button>Click me</Button>);
    expect(screen.getByRole("button", { name: /click me/i })).toBeInTheDocument();
  });

  it("applies variant classes", () => {
    render(<Button variant="destructive">Delete</Button>);
    const btn = screen.getByRole("button", { name: /delete/i });
    expect(btn.className).toMatch(/destructive/);
  });

  it("applies size classes", () => {
    render(<Button size="lg">Large</Button>);
    const btn = screen.getByRole("button", { name: /large/i });
    expect(btn.className).toMatch(/h-11/);
  });

  it("forwards disabled", () => {
    render(<Button disabled>Off</Button>);
    expect(screen.getByRole("button", { name: /off/i })).toBeDisabled();
  });

  it("calls onClick", () => {
    let clicked = 0;
    render(<Button onClick={() => clicked++}>Go</Button>);
    screen.getByRole("button", { name: /go/i }).click();
    expect(clicked).toBe(1);
  });
});