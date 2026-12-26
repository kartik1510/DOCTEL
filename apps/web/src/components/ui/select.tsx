"use client";

import * as React from "react";
import { ChevronDown, Check } from "lucide-react";
import { cn } from "@/lib/utils";

/**
 * Native `<select>` styled to match shadcn/ui. We avoid Radix-Select because
 * it's not in deps and we don't need its portal/composed affordances for the
 * small set of selects in this app. Same API: <Select value onValueChange>...
 */
interface SelectProps {
  value?: string;
  defaultValue?: string;
  onValueChange?: (v: string) => void;
  disabled?: boolean;
  name?: string;
  placeholder?: string;
  className?: string;
  children: React.ReactNode;
}

const SelectCtx = React.createContext<{
  value?: string;
  onChange?: (v: string) => void;
  name?: string;
} | null>(null);

function Select({
  value,
  defaultValue,
  onValueChange,
  disabled,
  name,
  placeholder,
  className,
  children,
}: SelectProps) {
  const [internal, setInternal] = React.useState<string | undefined>(
    defaultValue,
  );
  const current = value ?? internal;
  const handle = React.useCallback(
    (e: React.ChangeEvent<HTMLSelectElement>) => {
      setInternal(e.target.value);
      onValueChange?.(e.target.value);
    },
    [onValueChange],
  );
  // Pull <SelectItem> children to render as <option>s in the hidden native select
  // so form submission still works.
  const options: React.ReactNode[] = [];
  React.Children.forEach(children, (child) => {
    if (!React.isValidElement(child)) return;
    if (child.type === SelectContent) {
      React.Children.forEach(
        (child.props as { children?: React.ReactNode }).children,
        (grand) => {
          if (React.isValidElement(grand) && grand.type === SelectItem) {
            const gp = grand.props as {
              value: string;
              children?: React.ReactNode;
              disabled?: boolean;
            };
            options.push(
              <option key={gp.value} value={gp.value} disabled={gp.disabled}>
                {gp.children}
              </option>,
            );
          }
        },
      );
    }
  });
  return (
    <div className={cn("relative", className)}>
      <select
        name={name}
        disabled={disabled}
        value={current ?? ""}
        onChange={handle}
        className={cn(
          "flex h-10 w-full appearance-none rounded-md border border-input bg-background px-3 py-2 pr-8 text-sm ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50",
        )}
      >
        {placeholder !== undefined && (
          <option value="" disabled>
            {placeholder}
          </option>
        )}
        {options}
      </select>
      <ChevronDown className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 opacity-60" />
    </div>
  );
}

function SelectContent({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}

interface SelectItemProps {
  value: string;
  children: React.ReactNode;
  disabled?: boolean;
}

function SelectItem({ children, disabled }: SelectItemProps) {
  return (
    <span className={cn(disabled && "opacity-50")}>
      <Check className="hidden" />
      {children}
    </span>
  );
}

export { Select, SelectContent, SelectItem };