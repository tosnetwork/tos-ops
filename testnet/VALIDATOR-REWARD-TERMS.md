> Historical archive. Use commands and paths at the revisions specified in this document.

# Validator Reward Terms and Eligibility Policy

**Public testnet validator campaigns: December 5–19, 2026, and Epoch 10, December 21–28, 2026.**

| Campaign | Test | Reward per qualified participant | Invitation | Reward acceptance rules |
| --- | --- | --- | --- | --- |
| December 5–19, 2026 (epoch 9) | 14 days, 13 terms | 1,000 mainnet TOS | [ANNOUNCEMENT-20261205.md](ANNOUNCEMENT-20261205.md) | [REWARD-ACCEPTANCE-20261205.md](REWARD-ACCEPTANCE-20261205.md) |
| December 21–28, 2026 (Epoch 10) | 7 days, 6 terms | 600 mainnet TOS | [ANNOUNCEMENT-20261221.md](ANNOUNCEMENT-20261221.md) | [REWARD-ACCEPTANCE-20261221.md](REWARD-ACCEPTANCE-20261221.md) |

**Both campaigns: full reward for everyone who took part (2026-12-24).** An operator whose validator was in the elected set for at least one term of a campaign is a *qualified participant* of that campaign and receives its full reward. No uptime, report or other test condition applies. The seats are listed in the final rule of each campaign's reward acceptance rules. This replaces every statement below that makes the amount or the qualification depend on test results, a missed election or an early withdrawal. The eligibility, identity, payment and conduct rules of this policy are unchanged.

Each campaign is rewarded separately, under its own acceptance rules. "One reward per individual or organization" is per campaign: a participant who qualifies in both campaigns receives both rewards. Everything else in this policy applies to both campaigns alike; "the campaign" and "the test" below mean the one a participant took part in.

**Status: draft.** This policy is the single set of rules for every participant, in every country. It was to be finalised and published before testing began on December 5, 2026; it has not been finalised and remains a draft. Until it is final, any part of it may change. No conclusion has yet been reached that the campaign, the reward or the TOS token complies with the law of any particular jurisdiction. The following matters are not yet settled:

- the legal classification of the TOS token;
- the structure of the reward source;
- the entity that makes the payment;
- the services agreement between that entity and each participant.

If settling them requires it, the team may change the eligibility, documentation or payment terms for any jurisdiction, and will announce the change. From the start of a campaign's testing (December 5, 2026; for Epoch 10, December 21, 2026), section 8 limits such changes for that campaign.

**This policy is not legal, tax or financial advice.** Ask your own advisers about your situation.

Each campaign is described in its validator invitation (table above). If the two documents differ on any matter this policy covers, this policy prevails.

## 1. Definitions

- **Campaign:** the public testnet validator campaign described in the invitation.
- **Participant:** an individual, or an organization (a company or other legal entity), whose registration the coordinator has accepted. An organization registers and takes part through one individual who is authorised to act for it.
- **Operator:** the individual who actually controls a validator host and its consensus key, for themselves or for the organization they act for. One operator is one participant, however many hosts, wallets, pools or validators they run.
- **Paying entity:** the legal entity that will pay the reward and sign the services terms with each participant. It will be named in the final version of this policy.
- **Reward:** 1,000 mainnet TOS per qualified participant for the December 5–19 campaign and 600 mainnet TOS per qualified participant for Epoch 10, on the conditions below.
- **Team:** the core contributors who run the campaign, together with the paying entity and its affiliates.
- **Coordinator:** the team member who handles a participant's registration and onboarding.
- **Official channels:** the channels named in the invitation, together with the repository this policy is published in.

## 2. What the reward is, and what it is not

**What it is.**
- The reward is compensation for technical testing services: operating a validator on the public testnet, running the requested tests, and reporting verified results and feedback.
- It is earned by doing that work: in both campaigns, by operating a validator that was elected for at least one term.

**What it is not.**
- It is not offered as an investment, a sale of tokens, a share in any enterprise, or a promise of profit.
- No purchase, deposit, payment or contribution of any kind is required to take part or to qualify.
- The team makes no statement about the present or future price, market or liquidity of TOS. A TOS reward may have no market value when it is paid, or afterwards.

**Where it comes from.**
- The reward is a fixed amount: 1,000 TOS for the December 5–19 campaign and 600 TOS for Epoch 10. The paying entity intends to fund it from the staking rewards that validators operated by the TOS team earn on mainnet. It is not new issuance or an allocation from the genesis supply.
- The amount does not depend on how much those validators earn. Their earnings determine only when the instalments are paid.
- Payment can therefore start only after mainnet launches, and may come in instalments.
- Mainnet has no fixed launch date. If mainnet has not launched by December 31, 2027, or the paying entity announces before then that it will not launch, no reward is payable under this campaign.

**Who can receive it.**
- Every qualified participant receives the reward: the operator of an external **validator seat** and the operator of a **standby seat** alike: 1,000 TOS each in the December 5–19 campaign and 600 TOS each in Epoch 10 (owner ruling 2026-12-01). There is no fixed number of rewards. Neither campaign has standby seats (S = 0) or a waiting list; the published seat list replaces individual confirmations. The final external seat count E comes from the accepted bundle intake (December 3 23:59 UTC for the December 5–19 campaign, December 20 12:00 UTC for Epoch 10), and only qualified seated operators can receive a reward in a campaign.
- The general standby mechanism, allocated in neither campaign, runs the same validator node with a public lite server and the archive of the whole test. It holds no stake until the coordinator promotes it, in order, into a validator seat whose operator did not stake in an election; from then on it is a validator seat. Section 8 of the campaign's reward acceptance rules says how a standby seat qualifies.
- The reward source is unchanged. With more participants, paying every instalment can take longer.

**Losing a seat.**
- **Both campaigns (S = 0): a missed election does not vacate the seat.** The coordinator does not run `vacate`; the pool keeps its principal and the operator stakes again in the next election. Samples missed because the validator was not elected count as missed under the campaign's normal availability rule (85 % for the December 5–19 campaign, 80 % for Epoch 10), unless an existing exception excuses them. A missed election does not itself reduce the reward to a pro-rata payment. Voluntary withdrawal under section 8 is unchanged.
- **General mechanism for campaigns that allocate standbys only:** a validator seat whose pool has no stake at the coordinator's check before an election closes is vacated permanently and goes to standby #1, unless an exception for that election is recorded under the campaign's reward acceptance rules (X1 to X6). In such a campaign, the vacated operator is paid pro rata for verified days before the vacancy, by the section 8 withdrawal formula and section 6 payment terms. These vacancy and pro-rata rules do not apply to a missed election in either campaign.

**Limits.**
- A participant can receive the reward only once, however many validators they operate.
- One reward per individual or organization. An individual who acts for an organization in this campaign cannot also claim the reward as an individual, and an organization cannot claim it more than once through different individuals.

## 3. Eligibility

You may take part, and may receive the reward, only if all of the following are true. "You" means the participant: the individual, or the organization together with the individual who acts for it.

1. The individual who registers, whether for themselves or for an organization, has reached the age of majority where they live, and is at least 18 years old. Persons under that age may not register, even with a guardian's consent. An organization must be validly formed and existing under the law of the place where it is registered, and the individual must be authorised to act for it.
2. You can enter into a binding agreement under the law that applies to you.
3. You are not (and, for an organization, neither it nor anyone who owns or controls it is):
   - a person on a sanctions list maintained by the United Nations, the United States (including the U.S. Treasury's OFAC lists), the European Union or the United Kingdom; or
   - a person located in, ordinarily resident in or (for an organization) organised in a country or region subject to country-wide or region-wide sanctions under any of those regimes. At the date of this policy these include Cuba, Iran, North Korea, and the Crimea, so-called Donetsk People's Republic and so-called Luhansk People's Republic regions of Ukraine. The paying entity publishes the current list with the claim instructions.
4. Taking part, and receiving and holding the reward, are lawful for you where you live (for an organization, where it is registered) and where you are a tax resident.
5. You are not a member, employee or contractor of the team, the paying entity or any coordinator of this campaign, other than under this campaign's services terms. You are not an immediate family or household member of one, and you have no access to non-public information that gives an unfair advantage in qualifying. An organization is not the team, the paying entity or one of their affiliates. You are not participating on behalf of one of them, and you are not registering an identity for someone else; registering for an organization you are authorised to act for is not registering for someone else.
6. You meet the identity and tax documentation requirements in section 4 before payment.

**U.S. persons are not excluded.** U.S. citizens and U.S. tax residents may register and take part. To receive the reward, they must meet every condition in this policy, including any tax documentation the law requires under section 4.

By registering you confirm that you meet items 1 to 5 of this section. Payment-time screening (section 4) confirms it.

The paying entity may refuse a registration or a payment, or delay a payment, where the law or a sanctions rule requires it, or where a participant does not meet this section. It will give the reason unless the law forbids it.

## 4. Identity, sanctions screening and tax documentation

Before any reward is paid, each qualified participant must complete the steps below. They are collected only after mainnet launch, through a channel the team announces. They are never collected before then, and never through a direct message.

1. **Identity verification.**
   - Verify your identity with the verification provider the paying entity names. For an organization, this covers the organization and the individual who acts for it.
   - This is how one reward per individual or organization is enforced, and how sanctions screening is done.
   - Only identity documents go to the provider. Never send a private key, mnemonic, consensus seed or vault credential to anyone.
2. **Sanctions screening.** Your identity and your payment address are screened against the lists in section 3. A participant or address that fails screening is not paid.
3. **Tax documentation.**
   - Participants report their own taxes (section 5). The team does not collect tax forms as a matter of course.
   - Only where the law that applies to the paying entity requires it does the paying entity ask for a tax form, for example IRS Form W-9 from a U.S. person or Form W-8BEN from others.
   - A participant who does not provide documentation the law requires is not paid.
4. **Reporting and withholding.**
   - The paying entity may be required to report payments to tax authorities. For U.S. persons this may include an information return in the IRS Form 1099 series.
   - Where the law requires, it may withhold tax from the reward, for example backup withholding if the IRS notifies the paying entity that a U.S. person's taxpayer identification number is incorrect.
   - Because the reward is paid in TOS, the paying entity may deliver fewer TOS, or sell part of the reward, to cover an amount it must withhold.
   - Any amount withheld is reported as the law requires.
   - The paying entity does not increase the reward to cover tax.
5. **Payment address.** You provide a mainnet address that you control. A payment sent to the address you gave is final. The team cannot recover tokens sent to a wrong or lost address.

## 5. Taxes

**Self-reporting.** The campaign is open worldwide. At this stage TOS has no market price and no value in any fiat currency. Each participant, whether an individual or an organization, is responsible for determining whether the reward must be reported or taxed under the law of its own country or region, and for reporting it there. The reward is paid only after mainnet launch, and its tax treatment is judged when it is received, so it may differ from today.

**You alone are responsible for the taxes on the reward.** That includes income tax, social contributions (for U.S. individuals paid as contractors, this can include self-employment tax), value added or sales tax, and any tax due when you later sell, exchange or dispose of the reward. Ask your own tax adviser.

**General information, not advice.**
- Many tax authorities treat cryptocurrency received as payment for services as income, valued at its fair market value when it is received.
- In the United States, IRS guidance (Notice 2014-21 and later guidance on digital assets) treats virtual currency received as payment for services as income at its fair market value when it is received. U.S. federal income tax returns also ask whether the taxpayer received digital assets as payment for services.
- Even if TOS has no market price when you receive it, a tax authority may still value it, for example by the value of the services you provided.
- Your own treatment depends on your circumstances and the law that applies to you.

The team does not give tax advice and makes no representation about how the reward will be taxed in your case.

## 6. Payment terms

1. **When.** The reward is paid only after mainnet launches and only as the team-operated validators' rewards accrue, possibly in instalments. No payment date is guaranteed.
2. **Claim window.** Claim instructions are published after mainnet launch and include a claim window of at least 90 days. Section 4 is completed once, within that first window; later instalments go to the verified address.
   - The team announces the window in the official channels and also notifies each qualified participant at the contact handle they registered.
   - A delay caused by the paying entity or its verification provider extends the window.
   - A participant who does not complete section 4 within the window forfeits the reward.
3. **Form.** The reward is paid only in mainnet TOS, never in testnet tokens and never in cash or any other asset.
4. **No transfer of the claim.** The right to a pending reward is personal. It cannot be sold, assigned, pledged or transferred.
5. **Errors.** If a payment is made in error, or in excess of what this policy allows, the participant must return the same number of TOS to an address the paying entity names, within 30 days of being told.

## 7. Conduct and disqualification

The paying entity may disqualify a participant, withhold or reclaim a reward, and exclude them from future campaigns, if the participant does any of the following. It gives notice and its reasons, unless the law forbids it. The participant:

- registers more than one identity, registers for another person, or claims both for an organization and as an individual (Sybil or duplicate participation);
- colludes with other participants, or fabricates or alters test evidence, logs or results;
- attacks, disrupts or exploits the testnet, other participants' hosts or the team's infrastructure. Security issues must be reported privately, as described in the [TOS security policy](https://github.com/tosnetwork/tos/blob/main/SECURITY.md);
- asks for, shares or uses anyone else's keys or credentials;
- gives false information under sections 3 or 4; or
- breaks the law or this policy in connection with the campaign.

## 8. Changes and cancellation

- **Before a campaign's genesis (December 5, 2026; for Epoch 10, December 21, 2026):** the team may change or cancel the campaign and this policy by announcing it in the official channels.
- **After that campaign's genesis:** the team changes the published rules only to correct errors, in the participants' favor, or where the law requires it. Every change is announced.
  - A change that reduces a participant's reward or adds conditions applies only if the law requires it.
  - A participant who does not accept such a change may withdraw. They are then paid a pro-rata share of the reward, in proportion to the verified days of the test they completed (14 days in the December 5–19 campaign, 7 days in Epoch 10), on the payment terms of section 6, unless the law forbids that payment.
- If the campaign does not proceed, for example because fewer than five qualified external applicants register by the deadline, no reward is owed under it.

## 9. Personal data

- **What is collected for the test:** your operator name, contact handle, time zone, VPS public IP address and the public records you send.
- **What is collected for payment:** identity documentation, and tax documentation only where the law requires it (section 4), collected by the verification provider and the paying entity.
- **What it is used for:** running the test, verifying results, enforcing one reward per individual or organization, sanctions screening, tax compliance, and paying rewards. Nothing else.
- **How long it is kept:**
  - Test data needed to decide and pay rewards is kept until your reward is paid or forfeited, and is then deleted on request. If you give up the reward, you can ask for deletion sooner.
  - Identity and tax records are kept for as long as the law requires.
  - Data may also be kept where the law requires it, or to handle a dispute.
- **Public chain data** stays public.
- **Your rights:** where a data protection law gives you rights, such as access, correction or deletion, ask the coordinator to exercise them.

## 10. Risk and liability

**Testnet risk.**
- The testnet is experimental and provided as is.
- It may be paused, reset or ended at any time.
- Testnet TOS has no value.

**Your costs and your keys.**
- Participants run their own hosts and bear their own costs, including VPS, networking and electricity.
- Participants alone are responsible for the security of their keys.
- The team never accesses participants' hosts.

**Limitation of liability.** Nothing in this policy limits liability for fraud, wilful misconduct, gross negligence, death or personal injury, or any liability that the law does not allow to be limited. Subject to that, and to the extent the law allows, neither the team nor the paying entity is liable for indirect or consequential losses arising from the campaign, and their total liability to any participant is limited to the reward that participant has qualified for.

## 11. General

- **Relationship.** Participants act as independent contractors. Nothing in this policy creates employment, agency, partnership or a joint venture, and participants cannot bind the team or the paying entity.
- **Mandatory law.** Nothing in this policy removes rights you have under mandatory law, including consumer law, that cannot be excluded by agreement.
- **Withdrawal.** You may withdraw at any time by telling the coordinator. A participant who withdraws before qualifying (that is, before being elected for a term) receives no reward, except as section 8 provides.
- **The draft and the final policy.** If the final policy differs materially from this draft, you may withdraw without penalty.
- **Language.** The English version is binding. Translations are for convenience.
- **Severability.** If a provision is invalid, the rest remains in force.

## 12. Before this policy becomes final

The following were to be settled and stated here before December 5, 2026, and are still open:

- the paying entity's legal name and jurisdiction;
- the governing law and the way disputes are resolved;
- the services terms that each qualified participant accepts before payment;
- the identity verification provider;
- the data controller for personal data, and how to contact it;
- the TOS token's classification, the reward source and the payment structure, together with any jurisdiction-specific changes the law requires.

## 13. Contact

Questions about this policy go through the official channel named in the campaign's invitation. The team will never ask you for a private key, mnemonic, seed or payment.
