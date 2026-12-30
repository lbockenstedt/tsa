from __future__ import annotations

SAMPLE_STATES = [{"name": "Kansas", "code": "KS"}, {"name": "Missouri", "code": "MO"}]

SAMPLE_EVENTS = [
    {
        "stateCode": "KS",
        "name": "Kansas State Conference",
        "level": "STATE",
        "location": "Wichita Convention Center",
        "description": "Annual state conference for TSA members.",
        "startsAt": "2099-04-01T08:00:00Z",
        "endsAt": "2099-04-03T17:00:00Z"
    },
    {
        "stateCode": "KS",
        "name": "Kansas Regional Qualifier",
        "level": "REGIONAL",
        "location": "Topeka Expo",
        "description": "Regional qualifier for TSA members.",
        "startsAt": "2099-03-15T09:00:00Z",
        "endsAt": "2099-03-15T16:00:00Z"
    },
    {
        "stateCode": "MO",
        "name": "Missouri State Conference",
        "level": "STATE",
        "location": "Columbia Expo Hall",
        "description": "Annual state conference for TSA members.",
        "startsAt": "2099-04-05T08:00:00Z",
        "endsAt": "2099-04-07T17:00:00Z"
    },
    {
        "stateCode": "MO",
        "name": "Missouri Regional Qualifier",
        "level": "REGIONAL",
        "location": "Kansas City North Center",
        "description": "Regional qualifier for TSA members.",
        "startsAt": "2099-03-20T09:00:00Z",
        "endsAt": "2099-03-20T16:00:00Z"
    }
]

SAMPLE_USERS = [
    {
        "email": "ks.admin@tsa.local",
        "name": "KS Admin",
        "role": "ADMIN",
        "stateCode": "KS",
        "chapter": "Wichita",
        "judgeRequested": False,
        "label": "ADMIN"
    },
    {
        "email": "mo.admin@tsa.local",
        "name": "MO Admin",
        "role": "ADMIN",
        "stateCode": "MO",
        "chapter": "Columbia",
        "judgeRequested": False,
        "label": "ADMIN"
    },
    {
        "email": "judge1@ks.local",
        "name": "Judge 1 KS",
        "role": "JUDGE",
        "stateCode": "KS",
        "chapter": "Wichita",
        "judgeRequested": False,
        "label": "JUDGE"
    },
    {
        "email": "judge2@ks.local",
        "name": "Judge 2 KS",
        "role": "JUDGE",
        "stateCode": "KS",
        "chapter": "Lawrence",
        "judgeRequested": False,
        "label": "JUDGE"
    },
    {
        "email": "judge1@mo.local",
        "name": "Judge 1 MO",
        "role": "JUDGE",
        "stateCode": "MO",
        "chapter": "Columbia",
        "judgeRequested": False,
        "label": "JUDGE"
    },
    {
        "email": "student1@ks.local",
        "name": "Student 1 KS",
        "role": "COMPETITOR",
        "stateCode": "KS",
        "chapter": "Wichita High",
        "judgeRequested": False,
        "label": "COMPETITOR"
    },
    {
        "email": "student2@ks.local",
        "name": "Student 2 KS",
        "role": "COMPETITOR",
        "stateCode": "KS",
        "chapter": "Lawrence High",
        "judgeRequested": False,
        "label": "COMPETITOR"
    },
    {
        "email": "pending.judge@ks.local",
        "name": "Pending Judge KS",
        "role": "COMPETITOR",
        "stateCode": "KS",
        "chapter": "Topeka Tech",
        "judgeRequested": True,
        "label": "COMPETITOR"
    },
    {
        "email": "student1@mo.local",
        "name": "Student 1 MO",
        "role": "COMPETITOR",
        "stateCode": "MO",
        "chapter": "Columbia Central",
        "judgeRequested": False,
        "label": "COMPETITOR"
    }
]

SAMPLE_LOGINS = [{"email": u["email"], "password": "password", "role": u["label"]} for u in SAMPLE_USERS]

SAMPLE_SESSIONS = [
    {
        "eventName": "Kansas State Conference",
        "name": "Graphics Design",
        "description": "Design and create graphics.",
        "location": "Lab 204",
        "sessionType": "COMPETITION",
        "participationMode": "BOTH",
        "maxTeamSize": 3,
        "startsAt": "2099-04-10T09:00:00Z",
        "endsAt": "2099-04-10T18:00:00Z",
        "signupClosesAt": "2099-04-09T23:59:00Z",
        "slots": [
            {
                "room": "Lab 204 (In-Person)",
                "startsAt": "2099-04-10T09:00:00Z",
                "endsAt": "2099-04-10T12:00:00Z",
                "capacity": 12,
                "judgeCapacity": 2
            },
            {
                "room": "Lab 204 (In-Person)",
                "startsAt": "2099-04-10T15:00:00Z",
                "endsAt": "2099-04-10T18:00:00Z",
                "capacity": 12,
                "judgeCapacity": 2
            }
        ],
        "signups": [
            {
                "email": "judge1@ks.local",
                "role": "JUDGE",
                "approved": True,
                "slotIdx": 0,
                "isTeam": False,
                "teamName": "",
                "teamMembers": [],
                "chapter": "Wichita"
            },
            {
                "email": "student1@ks.local",
                "role": "COMPETITOR",
                "approved": True,
                "slotIdx": 0,
                "isTeam": False,
                "teamName": "",
                "teamMembers": [],
                "chapter": "Wichita High"
            }
        ]
    },
    {
        "eventName": "Kansas State Conference",
        "name": "Robotics Challenge",
        "description": "Build and program robots.",
        "location": "Arena A",
        "sessionType": "COMPETITION",
        "participationMode": "TEAM",
        "maxTeamSize": 4,
        "startsAt": "2099-04-11T09:00:00Z",
        "endsAt": "2099-04-11T16:00:00Z",
        "signupClosesAt": "2099-04-10T23:59:00Z",
        "slots": [
            {
                "room": "Arena A (In-Person)",
                "startsAt": "2099-04-11T09:00:00Z",
                "endsAt": "2099-04-11T12:00:00Z",
                "capacity": 8,
                "judgeCapacity": 3
            },
            {
                "room": "Virtual (Zoom)",
                "startsAt": "2099-04-11T13:00:00Z",
                "endsAt": "2099-04-11T16:00:00Z",
                "capacity": 8,
                "judgeCapacity": 3
            }
        ],
        "signups": [
            {
                "email": "student1@ks.local",
                "role": "COMPETITOR",
                "approved": True,
                "slotIdx": 0,
                "isTeam": True,
                "teamName": "Cyber Hawks",
                "teamMembers": ["Alice", "Bob"],
                "chapter": "Wichita High"
            },
            {
                "email": "student2@ks.local",
                "role": "COMPETITOR",
                "approved": True,
                "slotIdx": 1,
                "isTeam": True,
                "teamName": "Lawrence Bots",
                "teamMembers": ["Cara", "Dan"],
                "chapter": "Lawrence High"
            },
            {
                "email": "pending.judge@ks.local",
                "role": "JUDGE",
                "approved": False,
                "slotIdx": 0,
                "isTeam": False,
                "teamName": "",
                "teamMembers": [],
                "chapter": "Topeka Tech"
            }
        ]
    },
    {
        "eventName": "Kansas State Conference",
        "name": "Leadership Interviews",
        "description": "One-on-one leadership interviews.",
        "location": "Interview Room",
        "sessionType": "INTERVIEW",
        "participationMode": "BOTH",
        "maxTeamSize": 4,
        "startsAt": "2099-04-12T09:00:00Z",
        "endsAt": "2099-04-12T10:00:00Z",
        "signupClosesAt": "2099-04-11T23:59:00Z",
        "slots": [
            {
                "room": "Interview Room",
                "startsAt": "2099-04-12T09:00:00Z",
                "endsAt": "2099-04-12T09:15:00Z",
                "capacity": 1,
                "judgeCapacity": 2
            },
            {
                "room": "Interview Room",
                "startsAt": "2099-04-12T09:15:00Z",
                "endsAt": "2099-04-12T09:30:00Z",
                "capacity": 1,
                "judgeCapacity": 2
            },
            {
                "room": "Interview Room",
                "startsAt": "2099-04-12T09:30:00Z",
                "endsAt": "2099-04-12T09:45:00Z",
                "capacity": 1,
                "judgeCapacity": 2
            },
            {
                "room": "Interview Room",
                "startsAt": "2099-04-12T09:45:00Z",
                "endsAt": "2099-04-12T10:00:00Z",
                "capacity": 1,
                "judgeCapacity": 2
            }
        ],
        "signups": [
            {
                "email": "student1@ks.local",
                "role": "COMPETITOR",
                "approved": True,
                "slotIdx": 0,
                "isTeam": False,
                "teamName": "",
                "teamMembers": [],
                "chapter": "Wichita High"
            }
        ]
    },
    {
        "eventName": "Kansas Regional Qualifier",
        "name": "Webmaster Showcase",
        "description": "Showcase web development projects.",
        "location": "Media Lab",
        "sessionType": "COMPETITION",
        "participationMode": "TEAM",
        "maxTeamSize": 4,
        "startsAt": "2099-03-16T09:00:00Z",
        "endsAt": "2099-03-16T12:00:00Z",
        "signupClosesAt": "2099-03-15T23:59:00Z",
        "slots": [
            {
                "room": "Virtual (Teams)",
                "startsAt": "2099-03-16T09:00:00Z",
                "endsAt": "2099-03-16T12:00:00Z",
                "capacity": 10,
                "judgeCapacity": 2
            }
        ],
        "signups": []
    },
    {
        "eventName": "Missouri State Conference",
        "name": "Engineering Design",
        "description": "Design and build engineering projects.",
        "location": "Design Studio",
        "sessionType": "COMPETITION",
        "participationMode": "BOTH",
        "maxTeamSize": 4,
        "startsAt": "2099-04-06T09:00:00Z",
        "endsAt": "2099-04-06T12:00:00Z",
        "signupClosesAt": "2099-04-05T23:59:00Z",
        "slots": [
            {
                "room": "Grand Ballroom A (In-Person)",
                "startsAt": "2099-04-06T09:00:00Z",
                "endsAt": "2099-04-06T12:00:00Z",
                "capacity": 10,
                "judgeCapacity": 2
            }
        ],
        "signups": [
            {
                "email": "student1@mo.local",
                "role": "COMPETITOR",
                "approved": True,
                "slotIdx": 0,
                "isTeam": False,
                "teamName": "",
                "teamMembers": [],
                "chapter": "Columbia Central"
            }
        ]
    },
    {
        "eventName": "Missouri Regional Qualifier",
        "name": "Chapter Interviews",
        "description": "One-on-one chapter interviews.",
        "location": "Interview Room",
        "sessionType": "INTERVIEW",
        "participationMode": "BOTH",
        "maxTeamSize": 4,
        "startsAt": "2099-03-21T09:00:00Z",
        "endsAt": "2099-03-21T10:00:00Z",
        "signupClosesAt": "2099-03-20T23:59:00Z",
        "slots": [
            {
                "room": "Interview Room",
                "startsAt": "2099-03-21T09:00:00Z",
                "endsAt": "2099-03-21T09:15:00Z",
                "capacity": 1,
                "judgeCapacity": 2
            },
            {
                "room": "Interview Room",
                "startsAt": "2099-03-21T09:15:00Z",
                "endsAt": "2099-03-21T09:30:00Z",
                "capacity": 1,
                "judgeCapacity": 2
            }
        ],
        "signups": []
    }
]
