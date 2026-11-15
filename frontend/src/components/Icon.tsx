import { iconPaths, type IconName } from "@/lib/icons";

interface IconProps {
  name: IconName;
  /** Width and height in px. */
  size?: number;
  strokeWidth?: number;
  className?: string;
  /** Give it a name only when it stands alone and means something; next to text it's decorative (hidden). */
  label?: string;
}

/** One of the site's line icons (lib/icons.ts), in the current text color. Use instead of emoji. */
export default function Icon({ name, size = 16, strokeWidth = 2, className, label }: IconProps) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={["inline-block shrink-0 align-[-0.125em]", className].filter(Boolean).join(" ")}
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      // Static markup from lib/icons.ts (our own constants, never user input).
      dangerouslySetInnerHTML={{ __html: iconPaths(name) }}
    />
  );
}
