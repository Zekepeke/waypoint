import Link from "next/link";
import {
  forwardRef,
  type AnchorHTMLAttributes,
  type ButtonHTMLAttributes,
  type MouseEvent,
  type ReactNode,
} from "react";

import { cx } from "@/components/ui/cx";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
export type ButtonSize = "sm" | "md" | "lg";

interface ButtonOwnProps {
  variant?: ButtonVariant;
  size?: ButtonSize;
  /** Shows a spinner in place of the label (the label still sets the width), sets aria-busy, and blocks clicks. */
  loading?: boolean;
  children?: ReactNode;
}

type ButtonAsButton = ButtonOwnProps & Omit<ButtonHTMLAttributes<HTMLButtonElement>, keyof ButtonOwnProps> & { href?: undefined };
type ButtonAsLink = ButtonOwnProps &
  Omit<AnchorHTMLAttributes<HTMLAnchorElement>, keyof ButtonOwnProps | "href"> & { href: string; disabled?: boolean };

export type ButtonProps = ButtonAsButton | ButtonAsLink;

/** Thin wrapper over `.wp-button`. Pass `href` to render a Next `Link` with the same look. */
const Button = forwardRef<HTMLButtonElement | HTMLAnchorElement, ButtonProps>(function Button(props, ref) {
  const { variant = "primary", size = "md", loading = false, children, className, ...rest } = props;
  const classes = cx(
    "wp-button",
    `wp-button--${variant}`,
    size !== "md" && `wp-button--${size}`,
    className,
  );
  const content = loading ? (
    <>
      <span className="wp-button-label">{children}</span>
      <span className="wp-spinner" aria-hidden="true" />
    </>
  ) : (
    children
  );

  if (rest.href !== undefined) {
    const { href, disabled, onClick, ...anchor } = rest as ButtonAsLink;
    const inert = Boolean(disabled) || loading;
    return (
      <Link
        {...anchor}
        ref={ref as React.Ref<HTMLAnchorElement>}
        href={href}
        className={classes}
        aria-disabled={inert || undefined}
        aria-busy={loading || undefined}
        tabIndex={inert ? -1 : anchor.tabIndex}
        onClick={(e: MouseEvent<HTMLAnchorElement>) => {
          if (inert) {
            e.preventDefault();
            return;
          }
          onClick?.(e);
        }}
      >
        {content}
      </Link>
    );
  }

  const { disabled, onClick, type = "button", ...button } = rest as ButtonAsButton;
  return (
    <button
      {...button}
      ref={ref as React.Ref<HTMLButtonElement>}
      type={type}
      className={classes}
      disabled={disabled}
      // aria-disabled, not disabled, while loading: the button keeps focus and a submit button cannot fire twice.
      aria-disabled={loading || undefined}
      aria-busy={loading || undefined}
      onClick={(e: MouseEvent<HTMLButtonElement>) => {
        if (loading) {
          e.preventDefault();
          return;
        }
        onClick?.(e);
      }}
    >
      {content}
    </button>
  );
});

export default Button;
