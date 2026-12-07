import { PrismaClient, Role, SignupRole, ParticipationMode } from '@prisma/client';
import bcrypt from 'bcrypt';

const prisma = new PrismaClient();

/**
 * Seed the database with an admin user, a couple of judge/competitor users,
 * and sample events with rubrics and time slots so the end-to-end flow
 * can be exercised immediately after `prisma migrate dev`.
 */
async function main() {
  const passwordHash = await bcrypt.hash('password', 10);

  const admin = await prisma.user.upsert({
    where: { email: 'admin@tsa.local' },
    update: {},
    create: {
      email: 'admin@tsa.local',
      name: 'Org Admin',
      passwordHash,
      role: Role.ADMIN,
    },
  });

  const judge1 = await prisma.user.upsert({
    where: { email: 'judge1@tsa.local' },
    update: {},
    create: {
      email: 'judge1@tsa.local',
      name: 'Jamie Judge',
      passwordHash,
      role: Role.JUDGE,
    },
  });

  const comp1 = await prisma.user.upsert({
    where: { email: 'student1@tsa.local' },
    update: {},
    create: {
      email: 'student1@tsa.local',
      name: 'Sam Student',
      passwordHash,
      role: Role.COMPETITOR,
      chapter: 'Westside High TSA',
    },
  });

  // Pending judge applicant — a competitor who has requested to become a judge.
  const pendingJudge = await prisma.user.upsert({
    where: { email: 'pending.judge@tsa.local' },
    update: {},
    create: {
      email: 'pending.judge@tsa.local',
      name: 'Pat Pending',
      passwordHash,
      role: Role.COMPETITOR,
      judgeRequested: true,
      chapter: 'Central High TSA',
    },
  });

  const now = new Date();
  const startsAt = new Date(now.getTime() + 7 * 24 * 60 * 60 * 1000);
  const endsAt = new Date(startsAt.getTime() + 6 * 60 * 60 * 1000);
  const signupClosesAt = new Date(startsAt.getTime() - 24 * 60 * 60 * 1000);

  // --- Event 1: Spring Showcase 2026 (individual/both) ---
  const event = await prisma.event.upsert({
    where: { id: 1 },
    update: {},
    create: {
      name: 'Spring Showcase 2026',
      description: 'Annual student competition. Sign up to compete or to judge.',
      location: 'Main Campus Hall',
      startsAt,
      endsAt,
      signupClosesAt,
      status: 'OPEN',
      participationMode: ParticipationMode.BOTH,
      maxTeamSize: 4,
      rubric: {
        create: {
          criteria: [
            { name: 'Content', maxScore: 10, weight: 0.4 },
            { name: 'Delivery', maxScore: 10, weight: 0.4 },
            { name: 'Creativity', maxScore: 10, weight: 0.2 },
          ],
        },
      },
      timeSlots: {
        create: [
          {
            startsAt,
            endsAt: new Date(startsAt.getTime() + 60 * 60 * 1000),
            capacity: 3,
            room: 'Room A',
          },
          {
            startsAt,
            endsAt: new Date(startsAt.getTime() + 60 * 60 * 1000),
            capacity: 3,
            room: 'Room B',
          },
          {
            startsAt: new Date(startsAt.getTime() + 60 * 60 * 1000),
            endsAt: new Date(startsAt.getTime() + 2 * 60 * 60 * 1000),
            capacity: 3,
            room: 'Room A',
          },
        ],
      },
    },
    include: { timeSlots: true },
  });

  // Seed one competitor + one judge signup for event 1.
  const firstSlot = event.timeSlots[0];
  if (firstSlot) {
    await prisma.signup.upsert({
      where: { eventId_userId_role: { eventId: event.id, userId: comp1.id, role: SignupRole.COMPETITOR } },
      update: {},
      create: {
        eventId: event.id,
        userId: comp1.id,
        role: SignupRole.COMPETITOR,
        timeSlotId: firstSlot.id,
      },
    });
  }

  await prisma.signup.upsert({
    where: { eventId_userId_role: { eventId: event.id, userId: judge1.id, role: SignupRole.JUDGE } },
    update: {},
    create: {
      eventId: event.id,
      userId: judge1.id,
      role: SignupRole.JUDGE,
    },
  });

  // --- Event 2: Robotics Challenge 2026 (team) ---
  const roboticsStartsAt = new Date(now.getTime() + 14 * 24 * 60 * 60 * 1000);
  const roboticsEndsAt = new Date(roboticsStartsAt.getTime() + 8 * 60 * 60 * 1000);
  const roboticsSignupClosesAt = new Date(roboticsStartsAt.getTime() - 24 * 60 * 60 * 1000);

  const event2 = await prisma.event.upsert({
    where: { id: 2 },
    update: {},
    create: {
      name: 'Robotics Challenge 2026',
      description: 'Team-based robotics competition. Teams of up to 4 compete in design, performance, and documentation.',
      location: 'Engineering Building',
      startsAt: roboticsStartsAt,
      endsAt: roboticsEndsAt,
      signupClosesAt: roboticsSignupClosesAt,
      status: 'OPEN',
      participationMode: ParticipationMode.TEAM,
      maxTeamSize: 4,
      rubric: {
        create: {
          criteria: [
            { name: 'Design', maxScore: 10, weight: 0.35 },
            { name: 'Performance', maxScore: 10, weight: 0.4 },
            { name: 'Documentation', maxScore: 10, weight: 0.25 },
          ],
        },
      },
      timeSlots: {
        create: [
          {
            startsAt: roboticsStartsAt,
            endsAt: new Date(roboticsStartsAt.getTime() + 90 * 60 * 1000),
            capacity: 2,
            room: 'Arena 1',
          },
          {
            startsAt: roboticsStartsAt,
            endsAt: new Date(roboticsStartsAt.getTime() + 90 * 60 * 1000),
            capacity: 2,
            room: 'Arena 2',
          },
        ],
      },
    },
    include: { timeSlots: true },
  });

  // Seed one team competitor signup for student1 on event 2.
  const roboticsFirstSlot = event2.timeSlots[0];
  if (roboticsFirstSlot) {
    await prisma.signup.upsert({
      where: { eventId_userId_role: { eventId: event2.id, userId: comp1.id, role: SignupRole.COMPETITOR } },
      update: {},
      create: {
        eventId: event2.id,
        userId: comp1.id,
        role: SignupRole.COMPETITOR,
        timeSlotId: roboticsFirstSlot.id,
        isTeam: true,
        teamName: 'Cyber Hawks',
        teamMembers: ['Sam Student', 'Alex Rivera', 'Jordan Lee'],
        chapter: 'Westside High TSA',
      },
    });
  }

  console.log('Seed complete.');
  console.log('  Admin login: admin@tsa.local / password');
  console.log('  Judge login: judge1@tsa.local / password');
  console.log('  Competitor login: student1@tsa.local / password');
  console.log('  Pending judge login: pending.judge@tsa.local / password (judgeRequested=true, chapter=Central High TSA)');
  console.log(`  Sample event: ${event.name} (id=${event.id})`);
  console.log(`  Sample event: ${event2.name} (id=${event2.id}, participationMode=TEAM)`);
}

main()
  .catch((e) => {
    console.error(e);
    process.exit(1);
  })
  .finally(async () => {
    await prisma.$disconnect();
  });
