import React from "react";

interface WheelSafeNumberInputProps {
  value: number;
  onChange: (val: number) => void;
  min?: number;
  max?: number;
  step?: number;
  isFloat?: boolean;
  disabled?: boolean;
  className?: string;
  placeholder?: string;
}

/**
 * Number input that NEVER mutates on mouse wheel — scrolling always scrolls the page.
 */
export const WheelSafeNumberInput: React.FC<WheelSafeNumberInputProps> = ({
  value,
  onChange,
  min,
  max,
  step = 1,
  isFloat = false,
  disabled = false,
  className = "",
  placeholder,
}) => {
  const [draft, setDraft] = React.useState(String(value));
  const focusedRef = React.useRef(false);

  React.useEffect(() => {
    if (!focusedRef.current) {
      setDraft(String(value));
    }
  }, [value]);

  const commit = (raw: string) => {
    const parsed = isFloat ? parseFloat(raw) : parseInt(raw, 10);
    if (Number.isNaN(parsed)) {
      setDraft(String(value));
      return;
    }
    let clamped = parsed;
    if (min !== undefined) clamped = Math.max(min, clamped);
    if (max !== undefined) clamped = Math.min(max, clamped);
    setDraft(String(clamped));
    if (clamped !== value) onChange(clamped);
  };

  return (
    <input
      type="number"
      value={draft}
      step={step}
      min={min}
      max={max}
      disabled={disabled}
      placeholder={placeholder}
      onFocus={() => {
        focusedRef.current = true;
      }}
      onBlur={(e) => {
        focusedRef.current = false;
        commit(e.target.value);
      }}
      onChange={(e) => {
        setDraft(e.target.value);
        const parsed = isFloat
          ? parseFloat(e.target.value)
          : parseInt(e.target.value, 10);
        if (!Number.isNaN(parsed)) {
          let clamped = parsed;
          if (min !== undefined) clamped = Math.max(min, clamped);
          if (max !== undefined) clamped = Math.min(max, clamped);
          if (clamped !== value) onChange(clamped);
        }
      }}
      onWheel={(e) => {
        // Blur immediately so the browser never increments/decrements the number
        // and the wheel event scrolls the outer container cleanly.
        (e.currentTarget as HTMLInputElement).blur();
      }}
      className={`input-glass px-3 py-2 text-[13px] font-mono tabular-nums w-full ${className}`}
    />
  );
};

interface WheelSafeSelectProps {
  value: string;
  onChange: (val: string) => void;
  options: Array<{ value: string; label: string }>;
  disabled?: boolean;
  className?: string;
}

/**
 * Select dropdown that ignores mouse wheel when closed so scrolling never flips options.
 */
export const WheelSafeSelect: React.FC<WheelSafeSelectProps> = ({
  value,
  onChange,
  options,
  disabled = false,
  className = "",
}) => {
  return (
    <select
      value={value}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value)}
      onWheel={(e) => {
        if (document.activeElement === e.currentTarget) {
          e.currentTarget.blur();
        }
      }}
      className={`input-glass px-3 py-2 text-[13px] w-full cursor-pointer ${className}`}
    >
      {options.map((opt) => (
        <option key={opt.value} value={opt.value}>
          {opt.label}
        </option>
      ))}
    </select>
  );
};
