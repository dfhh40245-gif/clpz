import { forwardRef, type ButtonHTMLAttributes } from 'react';
import { clsx } from 'clsx';

interface ForgeButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  size?: 'sm' | 'md' | 'lg';
  pulse?: boolean;
}

/**
 * CLPZ primary action button — clean neutral fill, simple hover.
 */
const ForgeButton = forwardRef<HTMLButtonElement, ForgeButtonProps>(
  ({ className, size = 'md', pulse = true, disabled, ...props }, ref) => {
    return (
      <>
        <style>{`
          .forge-btn {
            position: relative;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            gap: 0.5rem;
            border: 0;
            cursor: pointer;
            border-radius: 9999px;
            background: #e9e7e2;
            color: #131315;
            font-weight: 600;
            letter-spacing: -0.01em;
            transition: background 0.2s ease, transform 0.15s ease;
            box-shadow: 0 1px 3px rgba(0, 0, 0, 0.3);
          }
          .forge-btn:hover:not(:disabled) {
            background: #f7f6f3;
            transform: translateY(-1px);
          }
          .forge-btn:active:not(:disabled) {
            transform: translateY(1px);
          }
          .forge-btn:disabled {
            opacity: 0.5;
            cursor: not-allowed;
          }

          /* Sizes */
          .forge-btn-sm { height: 32px; padding: 0 14px; font-size: 12px; }
          .forge-btn-md { height: 40px; padding: 0 20px; font-size: 13px; }
          .forge-btn-lg { height: 48px; padding: 0 28px; font-size: 15px; }
        `}</style>
        <button
          ref={ref}
          disabled={disabled}
          className={clsx(
            'forge-btn',
            `forge-btn-${size}`,
            pulse && 'forge-btn-pulse',
            className
          )}
          {...props}
        />
      </>
    );
  }
);

ForgeButton.displayName = 'ForgeButton';
export default ForgeButton;
