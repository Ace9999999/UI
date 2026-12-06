import React from "react";
import "./web-signin.css";

const featurePaths = [
  "M5 20V13M10 20V8M15 20V15M20 20V5",
  "M4 4h16v16H4zM8 8h8M8 12h8M8 16h5",
  "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zm0 4v4l3 2",
];

export function LoginLayout({locale, tools, heroLabel, heroTitle, features, summary, title, children, footer, note}) {
  return <main className="trade-signin" lang={locale}>
    <header className="trade-signin__header">
      <div className="trade-signin__brand"><img src="/brand/login-actinver.png" alt="ACTINVER" width="3840" height="1012"/></div>
      {tools}
    </header>
    <div className="trade-signin__layout">
      <aside className="trade-signin__markets" aria-label={heroTitle}>
        <div className="trade-signin__market-intro">
          <p className="trade-signin__kicker">{heroLabel}</p>
          <h2>{heroTitle}</h2>
        </div>
        <ul className="trade-signin__points">{features.map((text,index)=><li key={text}>
          <span className="trade-signin__feature-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
              <path d={featurePaths[index]}/>
            </svg>
          </span>
          {text}
        </li>)}</ul>
        {summary}
      </aside>
      <section className="trade-signin__access" aria-labelledby="trade-signin-title">
        <h1 id="trade-signin-title">{title}</h1>
        {children}
        {footer && <footer className="trade-signin__actions">{footer}</footer>}
        {note && <p className="trade-signin__disclosure">{note}</p>}
      </section>
    </div>
  </main>;
}

export function LoginField({id, label, children}) {
  return <div className="trade-signin__field">
    <label htmlFor={id}>{label}</label>
    <div className="trade-signin__input-group">{children}</div>
  </div>;
}
