import Link from "next/link";
import type { ElementType, HTMLAttributes, ReactNode } from "react";

import { cx } from "@/components/ui/cx";

export interface CardProps extends HTMLAttributes<HTMLElement> {
  /** Element to render when there is no `href`. Defaults to `div`. */
  as?: ElementType;
  /** Lifts on hover, like the trip cards. Implied by `href`. Otherwise the card is flat. */
  interactive?: boolean;
  /** Adds padding to the card itself, for cards without Card.Image / Card.Body. */
  padded?: boolean;
  /** Renders a Next `Link` as the card. */
  href?: string;
  children?: ReactNode;
}

/** Thin wrapper over `.wp-card`. Flat unless `interactive` or `href`. */
function Card({ as, interactive = false, padded = false, href, className, children, ...rest }: CardProps) {
  const classes = cx("wp-card", !(interactive || href) && "wp-card--flat", padded && "wp-card--padded", className);
  if (href !== undefined) {
    return (
      <Link {...(rest as HTMLAttributes<HTMLAnchorElement>)} href={href} className={classes}>
        {children}
      </Link>
    );
  }
  const Tag = as ?? "div";
  return (
    <Tag {...rest} className={classes}>
      {children}
    </Tag>
  );
}

function CardImage({ className, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div {...rest} className={cx("wp-card-image", className)} />;
}

function CardBody({ className, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div {...rest} className={cx("wp-card-body", className)} />;
}

Card.Image = CardImage;
Card.Body = CardBody;

export default Card;
