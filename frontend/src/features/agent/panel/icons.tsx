import type { SVGProps } from "react";

/** Small line icons for the agent panel, drawn on a 16 px grid and coloured by the text colour. */
function Icon(props: SVGProps<SVGSVGElement> & { d: string }) {
  const { d, ...rest } = props;
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...rest}
    >
      <path d={d} />
    </svg>
  );
}

export const BackIcon = () => <Icon d="M10 3 5 8l5 5" />;
export const FilesIcon = () => (
  <Icon d="M2.5 4.5a1 1 0 0 1 1-1h3l1.5 1.5h4.5a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1h-9a1 1 0 0 1-1-1z" />
);
export const MoreIcon = () => (
  <Icon d="M8 3.5v.01M8 8v.01M8 12.5v.01" strokeWidth="2" />
);
export const PlusIcon = () => <Icon d="M8 3v10M3 8h10" />;
export const SendIcon = () => <Icon d="M3 8h10M9 4l4 4-4 4" />;
export const StopIcon = () => (
  <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
    <rect x="4" y="4" width="8" height="8" rx="1.5" fill="currentColor" />
  </svg>
);
export const ArrowDownIcon = () => <Icon d="M8 3v10M4 9l4 4 4-4" />;
export const LockIcon = () => (
  <Icon d="M4.5 7.5h7v5h-7zM6 7.5V5.5a2 2 0 0 1 4 0v2" />
);
export const MarkIcon = () => (
  <svg width="44" height="44" viewBox="0 0 44 44" aria-hidden="true">
    <path
      d="M6 38C14 30 16 8 22 6s8 24 16 32c-6-3-10-8-16-8S12 35 6 38z"
      fill="currentColor"
      opacity="0.35"
    />
  </svg>
);
