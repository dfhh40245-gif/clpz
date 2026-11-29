import MallowSupportTemplate from "@/components/ui/mallow-support-template";
import "@/app/xp.css";

export default function Home() {
  return (
    <div
      style={{
        ["--primary" as any]: "#6d4aff",
        ["--secondary" as any]: "#a78bfa",
        ["--destructive" as any]: "#ef4444",
        ["--foreground" as any]: "#1f2937",
        ["--background" as any]: "#ffffff",
        ["--border" as any]: "#e5e7eb",
        ["--ring" as any]: "#6d4aff",
      }}
    >
      <MallowSupportTemplate brand="CLPZ" palette="lavender" />
    </div>
  );
}
