import React from "react";
import clsx from "clsx";

export default function StatCard({ title, value, sub, color = "text-white", icon: Icon }) {
  return (
    <div className="bg-dark-800 border border-dark-600 rounded-xl p-4 flex items-start gap-3">
      {Icon && (
        <div className="p-2 bg-dark-700 rounded-lg mt-0.5">
          <Icon size={18} className="text-blue-400" />
        </div>
      )}
      <div>
        <p className="text-xs text-gray-400 uppercase tracking-wider mb-1">{title}</p>
        <p className={clsx("text-2xl font-bold font-mono", color)}>{value}</p>
        {sub && <p className="text-xs text-gray-500 mt-0.5">{sub}</p>}
      </div>
    </div>
  );
}
