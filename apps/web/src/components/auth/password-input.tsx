"use client";

import { useState, type InputHTMLAttributes } from "react";
import { Input, cx } from "@/components/ui/primitives";

/** A password field with a show/hide toggle. The toggle never submits the form and keeps its own accessible name. */
export function PasswordInput({ className, ...props }: Omit<InputHTMLAttributes<HTMLInputElement>, "type">) {
  const [visible, setVisible] = useState(false);
  return (
    <div className="relative">
      <Input {...props} type={visible ? "text" : "password"} className={cx("pr-16", className)} />
      <button
        type="button"
        onClick={() => setVisible((v) => !v)}
        aria-label={visible ? "Hide password" : "Show password"}
        aria-pressed={visible}
        className="absolute inset-y-0 right-0 flex items-center rounded-r-lg px-3 text-xs font-medium text-slate-500 transition hover:text-indigo-600"
      >
        {visible ? "Hide" : "Show"}
      </button>
    </div>
  );
}
