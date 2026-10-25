"use client";

import {
  forwardRef,
  useId,
  type InputHTMLAttributes,
  type ReactNode,
  type TextareaHTMLAttributes,
} from "react";

import { cx } from "@/components/ui/cx";

interface FieldProps {
  label?: ReactNode;
  /** Error message. Marks the control invalid and is announced as an alert. */
  error?: string | null;
  hint?: ReactNode;
  /** Class for the outermost element Input renders (field, or the input wrap when there is no label/hint/error). */
  wrapperClassName?: string;
}

export interface InputProps extends InputHTMLAttributes<HTMLInputElement>, FieldProps {
  /** Rendered inside the right edge of the control, e.g. a `.wp-input-action` button. */
  adornment?: ReactNode;
}

export interface TextareaProps extends TextareaHTMLAttributes<HTMLTextAreaElement>, FieldProps {}

interface FieldShellProps extends FieldProps {
  id: string;
  describedBy?: string;
  control: ReactNode;
  adornment?: ReactNode;
}

function FieldShell({ id, label, error, hint, wrapperClassName, describedBy, control, adornment }: FieldShellProps) {
  const hasField = Boolean(label || hint || error);
  const wrapped = adornment ? (
    <div className={cx("wp-input-wrap", !hasField && wrapperClassName)}>
      {control}
      {adornment}
    </div>
  ) : (
    control
  );
  if (!hasField) return wrapped;
  return (
    <div className={cx("wp-field", wrapperClassName)}>
      {label && (
        <label htmlFor={id} className="wp-label">
          {label}
        </label>
      )}
      {wrapped}
      {error ? (
        <p id={describedBy} className="wp-helper wp-helper--error" role="alert">
          {error}
        </p>
      ) : (
        hint && (
          <p id={describedBy} className="wp-helper">
            {hint}
          </p>
        )
      )}
    </div>
  );
}

function useFieldIds(id: string | undefined, error: string | null | undefined, hint: ReactNode, describedBy?: string) {
  const autoId = useId();
  const fieldId = id ?? autoId;
  const helperId = error || hint ? `${fieldId}-helper` : undefined;
  return { fieldId, helperId, describedBy: cx(describedBy, helperId) || undefined };
}

/** Labelled text input over `.wp-field` + `.wp-control` + `.wp-helper`. Without label, hint or error it renders the bare control. */
const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { label, error, hint, wrapperClassName, adornment, id, className, "aria-describedby": ariaDescribedBy, "aria-invalid": ariaInvalid, ...native },
  ref,
) {
  const ids = useFieldIds(id, error, hint, ariaDescribedBy);
  return (
    <FieldShell
      id={ids.fieldId}
      label={label}
      error={error}
      hint={hint}
      wrapperClassName={wrapperClassName}
      describedBy={ids.helperId}
      adornment={adornment}
      control={
        <input
          {...native}
          ref={ref}
          id={ids.fieldId}
          className={cx("wp-control", className)}
          aria-invalid={error ? true : ariaInvalid}
          aria-describedby={ids.describedBy}
        />
      }
    />
  );
});

/** Same as Input, over a `<textarea>` with `.wp-textarea`. */
export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea(
  { label, error, hint, wrapperClassName, id, className, "aria-describedby": ariaDescribedBy, "aria-invalid": ariaInvalid, ...native },
  ref,
) {
  const ids = useFieldIds(id, error, hint, ariaDescribedBy);
  return (
    <FieldShell
      id={ids.fieldId}
      label={label}
      error={error}
      hint={hint}
      wrapperClassName={wrapperClassName}
      describedBy={ids.helperId}
      control={
        <textarea
          {...native}
          ref={ref}
          id={ids.fieldId}
          className={cx("wp-control", "wp-textarea", className)}
          aria-invalid={error ? true : ariaInvalid}
          aria-describedby={ids.describedBy}
        />
      }
    />
  );
});

export default Input;
