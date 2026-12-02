import dotenv from 'dotenv';
import path from 'path';
import { prisma } from '../lib/prisma';
import { ClinicService } from '../services/clinicService';

dotenv.config({ path: path.resolve(__dirname, '../../../.env') });

function parseArgs(argv: string[]) {
  const args = argv.slice(2);
  const named: Record<string, string> = {};
  const positional: string[] = [];

  for (let i = 0; i < args.length; i++) {
    const token = args[i];
    if (token.startsWith('--')) {
      const key = token.slice(2);
      const val = args[i + 1];
      if (val && !val.startsWith('--')) {
        named[key] = val;
        i++;
      }
    } else {
      positional.push(token);
    }
  }

  return {
    name: named.name || positional[0],
    address: named.address || positional[1],
    phone: named.phone || positional[2],
    inviteCode: named.invite || named.inviteCode || positional[3],
  };
}

async function main() {
  const { name, address, phone, inviteCode } = parseArgs(process.argv);
  if (!name || !address || !phone) {
    console.log('Usage:');
    console.log('  npm run clinic:create -- --name "<Hospital Name>" --address "<Address>" --phone "<Phone>" [--invite CODE]');
    console.log('  npm run clinic:create -- "<Hospital Name>" "<Address>" "<Phone>" [INVITE_CODE]');
    process.exit(1);
  }

  const res = await ClinicService.createClinic(
    { name, address, phone, inviteCode },
    'CLI_ONBOARDING'
  );

  console.log('\n✅ Clinic / Hospital Onboarded Successfully!');
  console.log(`• Clinic ID   : ${res.clinic.id}`);
  console.log(`• Name        : ${res.clinic.name}`);
  console.log(`• Invite Code : /link ${res.inviteCode}`);
  console.log(`• Telegram Deep-Link Payload: ${res.deepLinkCommand}\n`);
}

main()
  .catch((err) => {
    console.error('❌ Failed to create clinic:', err.message || err);
    process.exit(1);
  })
  .finally(async () => {
    await prisma.$disconnect();
  });

