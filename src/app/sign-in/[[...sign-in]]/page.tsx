import { SignIn } from '@clerk/nextjs';
import AuthShell from '@/app/components/AuthShell';

export default function Page() {
  return (
    <AuthShell>
      <SignIn />
    </AuthShell>
  );
}
