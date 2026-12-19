import { Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";

interface TutorNotAvailableProps {
  onCheckAgain: () => void;
  isChecking: boolean;
}

/** Shown instead of starting a Course whose tutor can't run yet. */
export function TutorNotAvailable({ onCheckAgain, isChecking }: TutorNotAvailableProps) {
  return (
    <div className="flex flex-1 items-center justify-center overflow-y-auto p-4">
      <div className="w-full max-w-md rounded-lg border bg-card p-6 text-center shadow-sm">
        <p className="text-sm">
          Your tutor isn&apos;t available yet. We&apos;re still getting it ready. Bookmark this page
          and come back soon: your place is saved.
        </p>
        <Button className="mt-5 gap-1.5" onClick={onCheckAgain} disabled={isChecking}>
          {isChecking && <Loader2 className="h-4 w-4 animate-spin" />}
          Check again
        </Button>
      </div>
    </div>
  );
}
