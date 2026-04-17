export default function SubAccountCard({ account }) {
  return (
    <div style={{ padding: "0.75rem", border: "1px solid var(--mongo-tint)", borderRadius: 8 }}>
      <strong style={{ color: "var(--mongo-text)" }}>{account.account_name}</strong>
      <div style={{ color: "var(--mongo-muted)" }}>{account.account_type}</div>
      <div style={{ color: "var(--mongo-text)" }}>Balance: {account.current_balance}</div>
    </div>
  );
}
