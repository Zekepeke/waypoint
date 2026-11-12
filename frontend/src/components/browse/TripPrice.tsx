/** A trip's price on its photo: what it comes to for one traveler as planned (not its owner's budget). */
export function tripPriceLabel(costUsd?: number | null): string | null {
  return costUsd != null && costUsd > 0 ? `$${Math.round(costUsd).toLocaleString("en-US")}` : null;
}

/** The place, and the price at the line's right end (nothing there when the price isn't known yet). */
export default function PlaceAndPrice({ place, title, costUsd, className = "" }: {
  place: string;
  title?: string;
  costUsd?: number | null;
  className?: string;
}) {
  const price = tripPriceLabel(costUsd);
  return (
    <p className={`flex items-baseline gap-3 ${className}`}>
      <span className="min-w-0 flex-1 truncate" title={title}>{place}</span>
      {price && (
        <span className="shrink-0 font-semibold" aria-label={`About ${price} per traveler`} title="Estimated cost per traveler">
          {price}
        </span>
      )}
    </p>
  );
}
