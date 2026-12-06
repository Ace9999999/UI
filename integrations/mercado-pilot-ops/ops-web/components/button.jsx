import { cva } from "class-variance-authority";

const buttonVariants = cva("ui-button", {
  variants: { variant: { neutral: "", primary: "ui-primary", sell: "ui-sell", ghost: "ui-ghost" } },
  defaultVariants: { variant: "neutral" },
});

export default function Button({ variant, className, type = "button", ...props }) {
  return <button type={type} className={buttonVariants({ variant, className })} {...props} />;
}
