import { useState } from "react";
import { nearestArea, round, searchAreas, type Area } from "../../lib/areas";
import NoteInput from "./NoteInput";

interface AreaPickerProps {
  label: string;
  value: Area | null;
  onChange: (area: Area | null) => void;
  /** Decimals kept from the device location: 2 (~1 km) for homes, 3 for a party. */
  precision?: 2 | 3;
  hint?: string;
  placeholder?: string;
}

type GeoState = "idle" | "locating" | "failed";

/** Pick an area from a short list, or let the browser locate you (rounded, never exact). */
export default function AreaPicker({ label, value, onChange, precision = 2, hint, placeholder }: AreaPickerProps) {
  const [query, setQuery] = useState(value?.label ?? "");
  const [geo, setGeo] = useState<GeoState>("idle");
  const matches = searchAreas(query);
  const canLocate = typeof navigator !== "undefined" && "geolocation" in navigator;

  const pick = (area: Area) => {
    onChange(area);
    setQuery(area.label);
  };

  const locate = () => {
    setGeo("locating");
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const lat = round(pos.coords.latitude, precision);
        const lng = round(pos.coords.longitude, precision);
        pick({ label: `Near ${nearestArea(lat, lng).label}`, lat, lng });
        setGeo("idle");
      },
      () => setGeo("failed"),
      { enableHighAccuracy: false, timeout: 8000, maximumAge: 600_000 },
    );
  };

  return (
    <div>
      <NoteInput
        label={label}
        value={query}
        placeholder={placeholder}
        autoComplete="off"
        hint={geo === "failed" ? "Couldn't find you. Pick an area instead." : hint}
        onChange={(e) => {
          setQuery(e.target.value);
          if (value && e.target.value !== value.label) onChange(null);
        }}
      />
      <div role="group" aria-label={`${label}: suggestions`} className="mt-3 flex flex-wrap gap-2">
        {canLocate && (
          <button
            type="button"
            onClick={locate}
            disabled={geo === "locating"}
            className="min-h-11 rounded-full border border-dashed border-lantern-soft/50 px-3.5 py-1.5 text-sm text-lantern-soft outline-none transition hover:border-lantern-soft focus-visible:ring-2 focus-visible:ring-lantern-soft"
          >
            {geo === "locating" ? "Finding you…" : "Use my location"}
          </button>
        )}
        {matches.map((a) => {
          const selected = value?.label === a.label;
          return (
            <button
              key={a.label}
              type="button"
              aria-pressed={selected}
              onClick={() => pick(a)}
              className={`min-h-11 rounded-full border px-3.5 py-1.5 text-sm outline-none transition focus-visible:ring-2 focus-visible:ring-lantern-soft ${
                selected
                  ? "border-lantern bg-lantern/20 text-window shadow-[0_0_12px_1px_rgb(255_181_71/0.35)]"
                  : "border-fog-strong text-slate-200/80 hover:border-lantern-soft/70"
              }`}
            >
              {a.label}
            </button>
          );
        })}
        {matches.length === 0 && !value && <p className="py-1.5 text-sm text-slate-300/60">No area by that name. Try a nearby one.</p>}
      </div>
      {value && value.label.startsWith("Near ") && (
        <p className="mt-2 text-xs text-slate-300/65">Located: {value.label.toLowerCase()} (rounded, not exact)</p>
      )}
    </div>
  );
}
