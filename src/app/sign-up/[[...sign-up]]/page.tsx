import { SignUp } from '@clerk/nextjs';
import AuthShell from '@/app/components/AuthShell';

export default function Page() {
  return (
    <AuthShell>
      <SignUp />
    </AuthShell>
  );
}
