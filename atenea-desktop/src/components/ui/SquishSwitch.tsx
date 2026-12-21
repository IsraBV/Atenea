import React from "react";
import { spawnClickSpark } from "./ClickSpark";

interface SquishSwitchProps {
  checked: boolean;
  onChange: (next: boolean) => void;
  disabled?: boolean;
  label?: string;
  description?: string;
}

export const SquishSwitch: React.FC<SquishSwitchProps> = ({
  checked,
  onChange,
  disabled = false,
  label,
  description,
}) => {
  const handleClick = (e: React.MouseEvent<HTMLButtonElement>) => {
    if (disabled) return;
    spawnClickSpark(e.clientX, e.clientY);
    onChange(!checked);
  };

  const toggleEl = (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={handleClick}
      className={`squish-switch ${checked ? "is-on" : ""}`}
    >
      <span className="squish-knob" />
    </button>
  );

  if (!label) return toggleEl;

  return (
    <div className="flex items-center justify-between gap-4 py-1.5">
      <div className="min-w-0">
        <div className="text-[13.5px] font-medium text-[#F8FAFC] leading-snug">
          {label}
        </div>
        {description && (
          <div className="text-xs text-[#7C8DB0] mt-0.5 leading-snug">
            {description}
          </div>
        )}
      </div>
      {toggleEl}
    </div>
  );
};
