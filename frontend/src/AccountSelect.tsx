import * as Select from "@radix-ui/react-select";
import { useId } from "react";

type AccountSelectProps = {
  label: string;
  accounts: string[];
  value: string;
  onValueChange: (value: string) => void;
  disabled: boolean;
  excludedAccount?: string;
};

export function AccountSelect({
  label,
  accounts,
  value,
  onValueChange,
  disabled,
  excludedAccount,
}: AccountSelectProps) {
  const id = useId();

  return (
    <div className="account-select">
      <label htmlFor={id}>{label}</label>
      <Select.Root value={value} onValueChange={onValueChange} disabled={disabled}>
        <Select.Trigger id={id} className="account-trigger">
          <Select.Value placeholder="Choose an account" />
          <Select.Icon asChild><span className="account-chevron" /></Select.Icon>
        </Select.Trigger>
        <Select.Portal>
          <Select.Content className="account-menu" position="popper" sideOffset={6}>
            <Select.Viewport className="account-viewport">
              {accounts.map((account, index) => account !== excludedAccount && (
                <Select.Item key={account} value={account} className="account-option">
                  <Select.ItemText>Account {index + 1} · {account.slice(0, 8)}</Select.ItemText>
                  <Select.ItemIndicator aria-hidden="true">✓</Select.ItemIndicator>
                </Select.Item>
              ))}
            </Select.Viewport>
          </Select.Content>
        </Select.Portal>
      </Select.Root>
    </div>
  );
}
