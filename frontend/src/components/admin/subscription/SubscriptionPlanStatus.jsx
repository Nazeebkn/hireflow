function SubscriptionPlanStatus({ isActive }) {
  const active = isActive === true;

  return (
    <span
      className={`inline-flex items-center gap-2 rounded-full px-3 py-1 text-xs font-semibold ${
        active
          ? "bg-success/10 text-success"
          : "bg-gray-100 text-gray-600"
      }`}
    >
      <span
        aria-hidden="true"
        className={`h-1.5 w-1.5 rounded-full ${
          active ? "bg-success" : "bg-gray-400"
        }`}
      />
      {active ? "Active" : "Inactive"}
    </span>
  );
}

export default SubscriptionPlanStatus;
