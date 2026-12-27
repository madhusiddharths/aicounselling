import { SignedIn, UserButton, SignedOut, SignInButton } from "@clerk/nextjs";
import Brand from "./Brand";

export default function Navbar() {
  return (
    <nav className="sticky top-0 z-50 border-b border-line-2 bg-canvas">
      <div className="wrap flex h-14 items-center justify-between">
        <Brand />

        <SignedOut>
          <SignInButton mode="modal">
            <button className="btn btn-line h-9">Sign in</button>
          </SignInButton>
        </SignedOut>
        <SignedIn>
          <UserButton />
        </SignedIn>
      </div>
    </nav>
  );
}
