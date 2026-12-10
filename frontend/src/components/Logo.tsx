type LogoProps = {
  className?: string;
};

/**
 * Symbol only, taken from the Newpage wordmark. The word “Newpage” is left
 * out so the mark can sit beside the product name.
 */
export function Logo({ className }: LogoProps) {
  return (
    <svg
      viewBox="0 0 32 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      className={className}
    >
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        d="M10.6667 0H21.3333H32L21.3333 10.6667H10.6667H0L10.6667 0Z"
        fill="#08BDB8"
      />
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        d="M21.3281 10.6667V21.3333V32L31.9948 21.3333V10.6667V0L21.3281 10.6667Z"
        fill="#FFCF36"
      />
      <path d="M21.3281 0V10.6667L31.9948 0H21.3281Z" fill="#008C85" />
      <path d="M21.3281 10.6667H31.9948V0L21.3281 10.6667Z" fill="#FF7F1F" />
    </svg>
  );
}
