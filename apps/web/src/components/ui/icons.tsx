import type { SVGProps } from "react";

function Icon(props: SVGProps<SVGSVGElement> & { d: string }) {
  const { d, ...rest } = props;
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      className="h-5 w-5"
      {...rest}
    >
      <path d={d} />
    </svg>
  );
}

export const HomeIcon = (p: SVGProps<SVGSVGElement>) => (
  <Icon d="M3 11.5 12 4l9 7.5M5.5 10v9.5h13V10" {...p} />
);
export const UsersIcon = (p: SVGProps<SVGSVGElement>) => (
  <Icon d="M16 19v-1.5a3.5 3.5 0 0 0-3.5-3.5h-5A3.5 3.5 0 0 0 4 17.5V19M10 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Zm10 8v-1.5a3.5 3.5 0 0 0-2.5-3.35M15.5 4.2a3.5 3.5 0 0 1 0 6.6" {...p} />
);
export const ChatIcon = (p: SVGProps<SVGSVGElement>) => (
  <Icon d="M20 12a8 8 0 0 1-11.6 7.1L4 20l1-4A8 8 0 1 1 20 12Z" {...p} />
);
export const CogIcon = (p: SVGProps<SVGSVGElement>) => (
  <Icon d="M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm7.4-2.6 1.6 1.2-1.5 2.6-1.9-.6a7 7 0 0 1-1.6.9l-.4 2h-3l-.4-2a7 7 0 0 1-1.6-.9l-1.9.6-1.5-2.6 1.6-1.2a7 7 0 0 1 0-1.8L4.8 9.4l1.5-2.6 1.9.6a7 7 0 0 1 1.6-.9l.4-2h3l.4 2c.6.2 1.1.5 1.6.9l1.9-.6 1.5 2.6-1.6 1.2a7 7 0 0 1 0 1.8Z" {...p} />
);
export const PhoneMissedIcon = (p: SVGProps<SVGSVGElement>) => (
  <Icon d="M4 5.5C4 12.4 9.6 18 16.5 18l2-2.5-3-2-1.5 1a8 8 0 0 1-3.5-3.5l1-1.5-2-3L4 5.5ZM16 4l4 4m0-4-4 4" {...p} />
);
export const CalendarIcon = (p: SVGProps<SVGSVGElement>) => (
  <Icon d="M7 3v3m10-3v3M4.5 9h15M6 5h12a1.5 1.5 0 0 1 1.5 1.5v12A1.5 1.5 0 0 1 18 20H6a1.5 1.5 0 0 1-1.5-1.5v-12A1.5 1.5 0 0 1 6 5Z" {...p} />
);
export const CardIcon = (p: SVGProps<SVGSVGElement>) => (
  <Icon d="M3.5 7.5A1.5 1.5 0 0 1 5 6h14a1.5 1.5 0 0 1 1.5 1.5v9A1.5 1.5 0 0 1 19 18H5a1.5 1.5 0 0 1-1.5-1.5v-9ZM3.5 10.5h17M7 15h3" {...p} />
);

export const SearchIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm10 2-4.3-4.3" {...p} />;
export const BellIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M6 9a6 6 0 1 1 12 0c0 6 2 7.5 2 7.5H4S6 15 6 9Zm4 10.5a2 2 0 0 0 4 0" {...p} />;
export const HelpIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm-2.5-11a2.6 2.6 0 1 1 3.7 2.4c-.8.4-1.2 1-1.2 1.8M12 16.5h.01" {...p} />;
export const ChartIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M4 20V10m6 10V4m6 16v-7m4 7H2" {...p} />;
export const BoltIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M13 3 5 13.5h6L10 21l8-10.5h-6L13 3Z" {...p} />;
export const SparkleIcon = (p: SVGProps<SVGSVGElement>) => (
  <Icon d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Zm7 12 .8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15Z" {...p} />
);
export const PhoneIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M5 4h3.5l1.5 4-2 1.5a11 11 0 0 0 5.5 5.5L15 13l4 1.5V18a2 2 0 0 1-2 2A13 13 0 0 1 3 6a2 2 0 0 1 2-2Z" {...p} />;
export const CheckIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="m5 12.5 4.5 4.5L19 7.5" {...p} />;
export const ChevronRightIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="m9 6 6 6-6 6" {...p} />;
export const ChevronLeftIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="m15 6-6 6 6 6" {...p} />;
export const ChevronDownIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="m6 9 6 6 6-6" {...p} />;
export const XIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M6 6l12 12M18 6 6 18" {...p} />;
export const DotsIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M5 12h.01M12 12h.01M19 12h.01" strokeWidth={2.6} {...p} />;
export const PanelIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M4 5h16v14H4V5Zm5 0v14" {...p} />;
export const ArrowRightIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M5 12h14m-6-6 6 6-6 6" {...p} />;
export const ClockIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm0-13v4.5l3 1.5" {...p} />;
export const PinIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M12 21s7-5.6 7-11a7 7 0 1 0-14 0c0 5.4 7 11 7 11Zm0-8.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z" {...p} />;
export const SendIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M4 12 20 4l-4 16-4.5-6.5L4 12Zm7.5 1.5L20 4" {...p} />;
export const UserIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 8a7 7 0 0 1 14 0" {...p} />;
export const ShieldIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M12 3 5 6v5.5c0 4.4 3 7.6 7 9.5 4-1.9 7-5.1 7-9.5V6l-7-3Zm-3 9 2.2 2.2L15.5 10" {...p} />;
export const LogoutIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M9 4H5v16h4m5-4 4-4-4-4m4 4H9" {...p} />;
export const TrendUpIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="m3 17 6-6 4 4 8-8m0 0h-5m5 0v5" {...p} />;
export const TargetIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm0-5a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm0-2.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3Z" {...p} />;
export const PlusIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M12 5v14M5 12h14" {...p} />;
export const WhatsAppIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M20 12a8 8 0 0 1-11.9 7L4 20l1.1-4A8 8 0 1 1 20 12Zm-11-3c.3 3 2.6 5.2 5.6 5.6l1.4-1.2-1.8-1-.9.7a4 4 0 0 1-2-2l.7-.9-1-1.8L9 9Z" {...p} />;
export const ListIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01" {...p} />;
export const CopyIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M9 9h10v11H9V9Zm-4 6V4h10" {...p} />;
export const MicIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Zm-5 10a5 5 0 0 0 10 0M12 19v3M9 22h6" {...p} />;
export const UserCheckIcon = (p: SVGProps<SVGSVGElement>) => <Icon d="M16 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2M8.5 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm8 0 2 2 4-4" {...p} />;

