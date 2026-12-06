export interface Viewer {
  uid: string;
  username: string | null;
}

const MAX_SHOWN = 4;

/**
 * The other members who have this trip open: small initials in circles, the username on hover or focus (a tap on a
 * touch screen), up to four
 * and then "+N". Renders nothing when nobody else is here.
 */
export default function ViewingNow({ viewers }: { viewers: Viewer[] }) {
  if (viewers.length === 0) return null;
  const shown = viewers.slice(0, MAX_SHOWN);
  const extra = viewers.length - shown.length;
  return (
    <div role="group" aria-label="Viewing now" className="flex items-center" style={{ paddingLeft: "var(--space-2)" }}>
      {shown.map((viewer) => {
        const name = viewer.username ? `@${viewer.username}` : "Another member";
        return (
          <span
            key={viewer.uid}
            tabIndex={0}
            role="img"
            aria-label={`${name} is viewing this trip`}
            className="wp-avatar group relative -ml-2 cursor-default focus-visible:z-10"
          >
            {(viewer.username ?? "?").slice(0, 1).toUpperCase()}
            <span
              aria-hidden="true"
              className="pointer-events-none absolute left-1/2 top-full z-50 mt-1 hidden -translate-x-1/2 whitespace-nowrap rounded bg-ink px-2 py-1 text-xs font-normal text-ground group-hover:block group-focus-visible:block [@media(hover:none)]:group-focus:block"
            >
              {name}
            </span>
          </span>
        );
      })}
      {extra > 0 && (
        <span role="img" aria-label={`${extra} more viewing this trip`} className="wp-avatar -ml-2">
          +{extra}
        </span>
      )}
    </div>
  );
}
